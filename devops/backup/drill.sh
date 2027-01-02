#!/usr/bin/env bash
# Restore drill (OPS-12): back up, restore into a scratch project, compare, time it, clean up.
# Runbook and recorded results: devops/runbooks/backup-restore.md
#
#   bash devops/backup/drill.sh main                      # source: the running main project, read-only
#   bash devops/backup/drill.sh seeded [CHUNKS] [OBJECTS] # source: a new seeded project (default 20000 and 300)
#   options (after the mode): --keep  leave the scratch projects running, to look at them
#
# main:   the main project is only read (pg_dump, pg_dumpall --globals-only, READ ONLY queries, S3 GETs). It must
#         already be running; the drill never starts, stops or changes it.
# seeded: a separate source project skillforge-drillsrc-<id> (own volumes, no ports) with Data Engineering's schema
#         (the normal first-start init), data/bench/generate.sql + build_index.sql, sample objects, and Backend's
#         schema (migrate) with two public skills. AFTER the backup, an admin who is not in the backup takes one skill
#         down through Backend's own takedown_skill (ledger first, then the database): the restore's ledger replay,
#         from the source's live ledger, must bring that takedown back.
# Both:   restore into skillforge-drill-<id>, compare row counts, table checksums and definitions (fingerprint.sql),
#         check pgvector, replay the ledger (restore.sh's gate), and record the timings in
#         backups/drill-<id>/drill-report.md (gitignored). Both need the API image skillforge-api:$SKILLFORGE_IMAGE_TAG
#         (or :local) built from a backend with Backend's BE-14; main also needs the main objectstore (the live ledger).
set -euo pipefail
BK_NAME=drill
# shellcheck source=devops/backup/lib.sh
. "$(dirname "$0")/lib.sh"

kind="${1:-}"
[ $# -gt 0 ] && shift
case "$kind" in
  main | seeded) ;;
  -h | --help) sed -n '2,20p' "$0"; exit 0 ;;
  *) bk_die "usage: drill.sh main | seeded [CHUNKS] [OBJECTS] [--keep]" ;;
esac
chunks=20000
sample=300
keep=no
numbers=0
while [ $# -gt 0 ]; do
  case "$1" in
    --keep) keep=yes ;;
    *[!0-9]* | '') bk_die "unknown argument: $1" ;;
    *) if [ "$numbers" = 0 ]; then chunks="$1"; else sample="$1"; fi; numbers=$((numbers + 1)) ;;
  esac
  shift
done
bk_require_env
api_image="skillforge-api:${SKILLFORGE_IMAGE_TAG:-local}"
docker image inspect "$api_image" > /dev/null 2>&1 ||
  bk_die "no API image $api_image: the restore's ledger replay (and the seeded drill's migrate and takedown) run in it. Build it from a backend with Backend's BE-14 (runbook, \"The ledger replay\")"

# The seeded drill's Backend rows (scratch projects only). The admin who takes the skill down after the backup is
# not in the backup: the restored database lacks them, which is the case Backend's #160 fixed.
drill_owner=0d0d0d0d-0000-4000-8000-000000000001
drill_admin_before=0d0d0d0d-0000-4000-8000-0000000000a1
drill_admin_after=0d0d0d0d-0000-4000-8000-0000000000a2
drill_skill=0d0d0d0d-0000-4000-8000-0000000000c1
drill_control=0d0d0d0d-0000-4000-8000-0000000000c2
drill_reason="restore drill: taken down after the backup"

id="$(bk_stamp)"
dir="$BK_ROOT/backups/drill-$kind-$id"
target="skillforge-drill-$id"
mkdir -p "$dir"
log="$dir/drill.log"
times="$dir/timings.tsv"
printf 'step\tseconds\n' > "$times"
step() { printf '%s\t%s\n' "$1" "$2" >> "$times"; }

if [ "$kind" = main ]; then
  source_project="$BK_MAIN_PROJECT"
  source_mode=main
  bk_running "$source_project" main postgres ||
    bk_die "the main project's postgres is not running. Start it yourself (docker compose up -d postgres); the drill never does"
else
  source_project="skillforge-drillsrc-$id"
  source_mode=isolated
  [ -f "$BK_ROOT/data/bench/generate.sql" ] || bk_die "data/bench/generate.sql not found: the seeded drill needs data/ checked out"
fi
bk_not_main "$target"

cleanup() {
  if [ "$keep" = yes ]; then
    local left="$target"
    [ "$kind" = main ] || left="$left $source_project"
    bk_say "--keep: left running: $left; remove each with: docker compose -p <name> down --volumes"
    return
  fi
  bk_remove_project "$target"
  [ "$kind" = main ] || bk_remove_project "$source_project"
  # The takedown's `run api` made the source's artifacts volume; down with the objectstore profile alone leaves it.
  if [ "$kind" = seeded ] && docker volume inspect "${source_project}_artifacts" > /dev/null 2>&1; then
    docker volume rm "${source_project}_artifacts" > /dev/null || bk_say "$source_project: removing its artifacts volume failed"
  fi
}
trap cleanup EXIT

total=$(bk_now)
bk_say "drill ($kind) $id: source $source_project, scratch target $target, report $dir"

if [ "$kind" = seeded ]; then
  bk_not_main "$source_project"
  t=$(bk_now)
  bk_dc "$source_project" isolated up -d --wait postgres objectstore >> "$log" 2>&1 || bk_die "$source_project did not start (log: $log)"
  bk_check_mounts "$source_project" isolated postgres
  bk_check_mounts "$source_project" isolated objectstore
  bk_dc "$source_project" isolated run --rm objectstore-init >> "$log" 2>&1 || bk_die "objectstore-init failed (log: $log)"
  step "seed: start the source project (first-start init, buckets)" "$(bk_since "$t")"
  t=$(bk_now)
  bk_psql "$source_project" isolated "$BK_DB" -v n_chunks="$chunks" -f - < "$BK_ROOT/data/bench/generate.sql" >> "$log" 2>&1 ||
    bk_die "generate.sql failed (log: $log)"
  step "seed: generate.sql ($chunks chunks)" "$(bk_since "$t")"
  t=$(bk_now)
  # One worker: a parallel build needs more than the container's 64 MB of shared memory.
  bk_psql "$source_project" isolated "$BK_DB" -v mwm=256MB -v workers=0 -f - < "$BK_ROOT/data/bench/build_index.sql" >> "$log" 2>&1 ||
    bk_die "build_index.sql failed (log: $log)"
  step "seed: build_index.sql (HNSW)" "$(bk_since "$t")"
  t=$(bk_now)
  bk_s3 "$source_project" isolated sample "$sample" >> "$log" 2>&1 || bk_die "sample objects failed (log: $log)"
  step "seed: $sample sample objects" "$(bk_since "$t")"
  t=$(bk_now)
  bk_dc "$source_project" isolated run --rm --no-deps migrate >> "$log" 2>&1 || bk_die "migrate (Backend's schema) failed (log: $log)"
  bk_psql "$source_project" isolated "$BK_DB" >> "$log" 2>&1 <<SQL || bk_die "seeding Backend's rows failed (log: $log)"
INSERT INTO users (id, email, role) VALUES
  ('$drill_owner', 'drill-owner@example.test', 'user'), ('$drill_admin_before', 'drill-admin-1@example.test', 'admin');
INSERT INTO skills (id, user_id, name, is_public) VALUES
  ('$drill_skill', '$drill_owner', 'drill-ledger-skill', true), ('$drill_control', '$drill_owner', 'drill-ledger-control', true);
INSERT INTO skill_versions (skill_id, version_number, spec_data) VALUES
  ('$drill_skill', 1, '{"name": "drill-ledger-skill"}'), ('$drill_control', 1, '{"name": "drill-ledger-control"}');
SQL
  step "seed: Backend's schema (migrate) and two public skills" "$(bk_since "$t")"
fi

# 1. Back up (read-only on the source).
t=$(bk_now)
bash "$BK_ROOT/devops/backup/backup.sh" -p "$source_project" -o "$dir/backup" >> "$log" 2>&1 || bk_die "backup failed (log: $log)"
step "backup (total)" "$(bk_since "$t")"
# The source as backed up, for step 4 (seeded: before the drill's own takedown changes it on purpose).
[ "$kind" = main ] || bk_pg_fingerprint "$source_project" "$source_mode" > "$dir/source-fingerprint-after.tsv"

# 1b. Seeded: a takedown AFTER the backup, by an admin created after it, through Backend's takedown_skill.
takedown_row=""
if [ "$kind" = seeded ]; then
  t=$(bk_now)
  bk_psql "$source_project" isolated "$BK_DB" -c \
    "INSERT INTO users (id, email, role) VALUES ('$drill_admin_after', 'drill-admin-2@example.test', 'admin')" >> "$log" 2>&1 ||
    bk_die "adding the second admin failed (log: $log)"
  # OPENROUTER_API_KEY empty: the api's compose secret needs the variable set, and the takedown calls no model.
  OPENROUTER_API_KEY='' bk_dc "$source_project" isolated run --rm --no-deps -T \
    -v "$BK_ROOT/devops/backup/drill_takedown.py:/opt/drill_takedown.py:ro" --entrypoint python api \
    /opt/drill_takedown.py "$drill_skill" "$drill_admin_after" "$drill_reason" > "$dir/takedown.out" 2>> "$log" ||
    bk_die "Backend's takedown in the source failed (log: $log)"
  takedown_row="$(tr -d '\r' < "$dir/takedown.out" | tail -1)"
  bk_say "taken down after the backup, in $source_project: $takedown_row"
  step "after the backup: a takedown through Backend's takedown_skill" "$(bk_since "$t")"
fi

# 2. Restore into the scratch project, which also compares the fingerprints and then replays the ledger (the
# gate). A backup without the buckets (no objectstore running in the source) is restored with --db-only, as
# restore.sh requires; the report says so. The live ledger is the source's.
t=$(bk_now)
result=pass
restore_rc=0
restore_args=(--ledger-from "$source_project")
[ -f "$dir/backup/objects/objects.tar" ] || restore_args+=(--db-only)
bash "$BK_ROOT/devops/backup/restore.sh" -p "$target" -r "$dir/restore" "${restore_args[@]}" "$dir/backup" >> "$log" 2>&1 || restore_rc=$?
[ "$restore_rc" = 0 ] || result=FAIL
step "restore + verify (total)" "$(bk_since "$t")"

# 3. pgvector checks, when there are embeddings: the index is used, and exact search gives the same answers.
vector_rows=""
if [ "$result" = pass ] && grep -q $'^table\tknowledge.embeddings\t[1-9]' "$dir/backup/postgres/fingerprint.tsv"; then
  query="SELECT embedding FROM knowledge.embeddings ORDER BY chunk_id LIMIT 1"
  exact="SET enable_indexscan = off; SET enable_bitmapscan = off; SELECT chunk_id FROM knowledge.embeddings ORDER BY embedding <=> ($query) LIMIT 10"
  plan="EXPLAIN (COSTS OFF) SELECT chunk_id FROM knowledge.embeddings ORDER BY embedding <=> ($query) LIMIT 10"
  bk_psql "$source_project" "$source_mode" "$BK_DB" -At -c "BEGIN READ ONLY" -c "$exact" -c "COMMIT" | tr -d '\r' > "$dir/exact-source.txt"
  bk_psql "$target" scratch "$BK_DB" -At -c "$exact" | tr -d '\r' > "$dir/exact-restore.txt"
  bk_psql "$target" scratch "$BK_DB" -At -c "$plan" | tr -d '\r' > "$dir/plan-restore.txt"
  if cmp -s "$dir/exact-source.txt" "$dir/exact-restore.txt" && [ "$(wc -l < "$dir/exact-source.txt")" -eq 10 ]; then
    vector_rows+="| Exact top-10 of a stored vector, source = restore | pass |"$'\n'
  else
    vector_rows+="| Exact top-10 of a stored vector, source = restore | FAIL |"$'\n'; result=FAIL
  fi
  if grep -q 'embeddings_hnsw_cosine_idx' "$dir/plan-restore.txt"; then
    vector_rows+="| The planner uses the restored HNSW index | pass |"$'\n'
  else
    vector_rows+="| The planner uses the restored HNSW index | FAIL |"$'\n'; result=FAIL
  fi
fi

# 3b. The ledger gate. restore.sh exits 0 only when the replay ran and every event is in the database (4 when the
# gate stayed closed). Seeded: the takedown made after the backup must be back in the restored database.
ledger_rows=""
gate="$(awk -F'\t' '$1 == "gate" { print $2 }' "$dir/restore/ledger-replay.tsv" 2> /dev/null || true)"
if [ "$restore_rc" = 0 ] && [ "$gate" = open ]; then
  ledger_rows+="| Ledger replay from the live ledger in \`$source_project\` ($(awk -F'\t' '$1 == "ledger_events" { print $2 }' "$dir/restore/ledger-replay.tsv") events), every event in the database: the gate opened | pass |"$'\n'
else
  ledger_rows+="| Ledger replay: restore.sh exited $restore_rc, gate ${gate:-not reached} ($dir/restore/ledger-replay.log) | FAIL |"$'\n'
  result=FAIL
fi
if [ "$kind" = seeded ] && [ "$restore_rc" = 0 ]; then
  got="$(bk_psql "$target" scratch "$BK_DB" -At -F $'\t' <<SQL | tr -d '\r'
SELECT 'skill', is_public, taken_down_by, takedown_reason FROM skills WHERE id = '$drill_skill';
SELECT 'control', is_public, taken_down_at IS NULL, '' FROM skills WHERE id = '$drill_control';
SELECT 'audit', count(*), max(admin_id::text), '' FROM moderation_audit_log WHERE skill_id = '$drill_skill';
SELECT 'admin_in_db', EXISTS (SELECT 1 FROM users WHERE id = '$drill_admin_after'), '', '';
SQL
)"
  printf '%s\n' "$got" > "$dir/ledger-check.tsv"
  want="$(printf 'skill\tf\t%s\t%s\ncontrol\tt\tt\t\naudit\t1\t%s\t\nadmin_in_db\tf\t\t' \
    "$drill_admin_after" "$drill_reason" "$drill_admin_after")"
  if [ "$got" = "$want" ]; then
    ledger_rows+="| The takedown made after the backup (Backend's takedown_skill, by an admin not in the backup) is back after the restore: skill private, taken down by that admin, 1 audit row; the control skill still public | pass |"$'\n'
  else
    ledger_rows+="| The takedown made after the backup is back after the restore (got: $(printf '%s' "$got" | tr '\t\n' ' ;')) | FAIL |"$'\n'
    result=FAIL
  fi
fi

# 4. Did the source change while the drill ran? (main: something else writing to it. seeded: compared as backed up,
# before the drill's own takedown.)
t=$(bk_now)
[ "$kind" = seeded ] || bk_pg_fingerprint "$source_project" "$source_mode" > "$dir/source-fingerprint-after.tsv"
source_note="unchanged during the drill"
[ "$kind" = main ] || source_note="unchanged between seeding and the backup; then the drill's own takedown changed it, on purpose"
cmp -s "$dir/backup/postgres/fingerprint.tsv" "$dir/source-fingerprint-after.tsv" ||
  source_note="CHANGED during the drill (something wrote to it); compare against the backup's fingerprint only"
step "source fingerprint again" "$(bk_since "$t")"
step "drill (total)" "$(bk_since "$total")"

# 5. The report.
fp="$dir/backup/postgres/fingerprint.tsv"
{
  echo "# Restore drill ($kind), $id"
  echo
  echo "Result: **$result**"
  echo
  echo "- Source: \`$source_project\` ($([ "$kind" = main ] && echo "the main project, read-only" || echo "seeded: $chunks chunks, $sample objects")), $source_note"
  echo "- Target: \`$target\` (scratch: own volumes, no ports, removed afterwards unless --keep)"
  echo "- $(grep '^server:' "$dir/backup/postgres/versions.txt")"
  grep '^extension:' "$dir/backup/postgres/versions.txt" | sed 's/^/- /'
  grep '^NOT IN THIS BACKUP' "$dir/backup/postgres/versions.txt" | sed 's/^/- /' || true
  echo "- Dump: $(du -h "$dir/backup/postgres/skillforge.dump" | cut -f1); backup folder: $(du -sh "$dir/backup" | cut -f1)"
  echo
  echo "| Check | Result |"
  echo "|---|---|"
  if [ -f "$dir/restore/postgres-fingerprint.diff" ] && [ ! -s "$dir/restore/postgres-fingerprint.diff" ]; then
    echo "| Postgres fingerprint equal ($(grep -c $'^table\t' "$fp") tables, $(grep -vc $'^constraint_text\t' "$fp") lines: row counts, checksums, definitions, roles) | pass |"
  else
    echo "| Postgres fingerprint equal | FAIL |"
  fi
  if [ -s "$dir/restore/constraint-text.diff" ]; then
    echo "| Note: $(grep -c '^>' "$dir/restore/constraint-text.diff") constraint(s) print differently after the restore, same rule after normalising (restore/constraint-text.diff) | note |"
  fi
  if [ -f "$dir/backup/objects/fingerprint.tsv" ]; then
    if [ -f "$dir/restore/objects-fingerprint.diff" ] && [ ! -s "$dir/restore/objects-fingerprint.diff" ]; then
      echo "| Objects fingerprint equal ($(grep -c $'^object\t' "$dir/backup/objects/fingerprint.tsv") objects: keys, sizes, sha256, content types, metadata, lifecycle) | pass |"
    else
      echo "| Objects fingerprint equal | FAIL |"
    fi
  else
    echo "| Objects: not in this backup (no objectstore running in the source), restored with --db-only | n/a |"
  fi
  printf '%s' "$vector_rows"
  printf '%s' "$ledger_rows"
  echo
  echo "Rows per table (source = restore):"
  echo
  echo "| Table | Rows |"
  echo "|---|---|"
  awk -F'\t' '$1 == "table" { split($3, v, " "); printf "| %s | %s |\n", $2, v[1] }' "$fp"
  echo
  echo "Timings (seconds):"
  echo
  echo "| Step | Seconds |"
  echo "|---|---|"
  tail -n +2 "$times" | awk -F'\t' '{ printf "| %s | %s |\n", $1, $2 }'
  tail -n +2 "$dir/backup/timings.tsv" | awk -F'\t' '{ printf "| backup: %s | %s |\n", $1, $2 }'
  [ -f "$dir/restore/timings.tsv" ] && tail -n +2 "$dir/restore/timings.tsv" | awk -F'\t' '{ printf "| restore: %s | %s |\n", $1, $2 }'
} > "$dir/drill-report.md"

cat "$dir/drill-report.md" >&2
[ "$result" = pass ] || bk_die "the drill FAILED (log: $log, report: $dir/drill-report.md)"
bk_say "drill passed: $dir/drill-report.md"

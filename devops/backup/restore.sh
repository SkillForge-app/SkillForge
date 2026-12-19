#!/usr/bin/env bash
# Restore a backup from backup.sh (OPS-12) into a compose project, then prove it: the restored fingerprints must
# equal the backup's. Runbook: devops/runbooks/backup-restore.md
#
#   bash devops/backup/restore.sh -p <scratch project> backups/<backup>     # the normal use, and the drill's
#   bash devops/backup/restore.sh -p skillforge --into-main backups/<backup> # REPLACES the main database
#
# A scratch project gets its own containers and volumes (<project>_pgdata, <project>_objectdata), no ports and no
# first-start init; remove it afterwards with:  docker compose -p <project> down --volumes
# The target database and buckets must hold no data: a restore never merges into, or overwrites, data. Both are
# checked before anything is written, so a refusal leaves the database and the buckets as they were.
# A backup without objects/objects.tar is refused: restoring it would leave the buckets as they are, so the
# database and the files could disagree. Options for that case:
#   --db-only       restore the database alone (also skips the objects.tar of a backup that has one). The target
#                   must still have no objects: empty buckets, or no objectstore volume at all
#   --keep-buckets  with --db-only: leave the target's buckets as they are, even with objects in them. Only when
#                   you know they belong to this backup
# The deny-list of removed URLs (scraping/deny-list.tar, OPS-09), when the backup has it, is restored in every mode,
# --db-only included: it is MERGED into the target's volume <project>_scraping-deny-list (created if missing), never
# replaced, because a removal recorded after the backup must survive the restore. It is written first, before the
# database, as remove-url does, so a crawl cannot bring back a removed page while the restore runs.
# Report (gitignored): backups/restore-<project>-<UTC time>/ (fingerprints, diffs, timings), or -r DIR.
set -euo pipefail
BK_NAME=restore
# shellcheck source=devops/backup/lib.sh
. "$(dirname "$0")/lib.sh"

project=""
report=""
into_main=no
db_only=no
keep_buckets=no
backup=""
while [ $# -gt 0 ]; do
  case "$1" in
    -p) project="${2:?-p needs a project}"; shift 2 ;;
    -r) report="${2:?-r needs a directory}"; shift 2 ;;
    --into-main) into_main=yes; shift ;;
    --db-only) db_only=yes; shift ;;
    --keep-buckets) keep_buckets=yes; shift ;;
    -h | --help) sed -n '2,22p' "$0"; exit 0 ;;
    -*) bk_die "unknown argument: $1 (see --help)" ;;
    *) [ -z "$backup" ] || bk_die "one backup directory only"; backup="$1"; shift ;;
  esac
done
[ -n "$project" ] || bk_die "-p <project> is required"
if [ -z "$backup" ] || [ ! -d "$backup" ]; then bk_die "give the backup directory (from backup.sh)"; fi
bk_valid_project "$project"
[ "$keep_buckets" = no ] || [ "$db_only" = yes ] ||
  bk_die "--keep-buckets is only for --db-only: a backup's objects are restored only into empty buckets"
bk_require_env
backup="$(cd "$backup" && { pwd -W 2> /dev/null || pwd; })"
[ -n "$report" ] || report="$BK_ROOT/backups/restore-${project}-$(bk_stamp)"

if [ "$project" = "$BK_MAIN_PROJECT" ]; then
  [ "$into_main" = yes ] || bk_die "'$project' is the main project: restore into a scratch project, or pass --into-main"
  mode=main
else
  [ "$into_main" = no ] || bk_die "--into-main is only for the project $BK_MAIN_PROJECT"
  mode=scratch
fi

# The database and the buckets go together: a backup without the buckets restores only with --db-only.
with_objects=no
if [ -f "$backup/objects/objects.tar" ]; then
  [ "$db_only" = yes ] || with_objects=yes
elif [ "$db_only" = no ]; then
  bk_die "$backup has no objects/objects.tar (backup.sh found no objectstore running, or had --no-objects). Restoring it would leave the target's buckets as they are, so the database and the files could disagree. Back up again with the objectstore running, or pass --db-only to restore the database alone"
fi

umask 077
mkdir -p "$report"
timings="$report/timings.tsv"
printf 'step\tseconds\n' > "$timings"

bk_say "checking the backup's checksums"
(cd "$backup" && sha256sum --quiet -c SHA256SUMS) || bk_die "$backup: SHA256SUMS does not match: the backup is damaged"

t=$(bk_now)
if [ "$mode" = scratch ]; then
  bk_say "starting the scratch project $project"
  if [ "$with_objects" = yes ]; then
    bk_dc "$project" "$mode" up -d --wait postgres objectstore > /dev/null 2>&1 || bk_die "$project: did not start"
  else
    bk_dc "$project" "$mode" up -d --wait postgres > /dev/null 2>&1 || bk_die "$project: did not start"
  fi
else
  bk_running "$project" "$mode" postgres || bk_die "$project: postgres is not running"
  [ "$with_objects" = no ] || bk_running "$project" "$mode" objectstore || bk_die "$project: objectstore is not running"
fi
printf 'start the target\t%s\n' "$(bk_since "$t")" >> "$timings"
bk_check_mounts "$project" "$mode" postgres
[ "$with_objects" = no ] || bk_check_mounts "$project" "$mode" objectstore

# Refuse a target that holds data: list every user table with at least one row.
nonempty="$(bk_psql "$project" "$mode" "$BK_DB" -At <<'SQL' | tr -d '\r'
SELECT format('SELECT %L WHERE EXISTS (SELECT 1 FROM ONLY %I.%I)', n.nspname || '.' || c.relname, n.nspname, c.relname)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'r' AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
\gexec
SQL
)"
[ -z "$nonempty" ] || bk_die "$project: the database already holds data (${nonempty//$'\n'/, }): restore only into an empty one"

# Refuse buckets that hold objects, before the database is touched: s3tool's restore checks too, but only after
# the database has been replaced. With --db-only the buckets stay as they are, so they must be empty as well (or
# not exist), unless --keep-buckets says they belong to this backup.
buckets_empty() {
  local out rc=0
  out="$(bk_s3 "$project" "$mode" check-empty 2>&1)" || rc=$?
  case "$rc" in
    0) bk_say "the buckets hold no objects" ;;
    3) bk_die "$project: the buckets already hold objects ($(printf '%s' "$out" | tr -d '\r' | grep 'not empty' | sed 's/^s3tool: //')). Nothing was changed. $1" ;;
    *) printf '%s\n' "$out" >&2
       bk_die "$project: could not check the buckets (s3tool check-empty, exit $rc). Nothing was changed. If it printed its usage, the S3 tools image predates the check: docker compose --profile objectstore build objectstore-init" ;;
  esac
}
if [ "$with_objects" = yes ]; then
  buckets_empty "Restore only into empty buckets: a scratch project, or a fresh objectdata volume (runbook)"
elif [ "$keep_buckets" = yes ]; then
  bk_say "--db-only --keep-buckets: the buckets are not checked and stay as they are"
elif bk_running "$project" "$mode" objectstore; then
  buckets_empty "With --db-only they would stay as they are, beside a database from the backup. Empty them (a fresh objectdata volume, runbook), or pass --keep-buckets if they belong to this backup"
elif docker volume inspect "${project}_objectdata" > /dev/null 2>&1; then
  bk_die "$project: the objectstore is not running, but its volume ${project}_objectdata exists, so it may hold objects. Nothing was changed. Start it (docker compose -p $project --profile objectstore up -d objectstore) so the buckets can be checked, or pass --keep-buckets if they belong to this backup"
else
  bk_say "no objectstore volume in $project: no buckets to check"
fi

# Into main: the typed confirmation comes last, after every read-only check, right before the first write.
if [ "$mode" = main ]; then
  [ -t 0 ] || bk_die "--into-main needs a terminal for the confirmation"
  printf 'This DROPS the database %s of the main project and replaces it with %s%s.\nType "restore %s" to go on: ' \
    "$BK_DB" "$backup" "$([ "$with_objects" = yes ] && echo ", buckets included" || echo " (database only)")" "$project" >&2
  read -r answer
  [ "$answer" = "restore $project" ] || bk_die "not confirmed"
fi

# The deny-list first (see the top): the union of the target's keys and the backup's, and the audit lines of both
# (the target's first, then the backup's that it lacks). Owned by uid 10001, the crawler image's remove-url.
deny_tar="$backup/scraping/deny-list.tar"
if [ -f "$deny_tar" ]; then
  t=$(bk_now)
  deny_volume="$(bk_deny_volume "$project")"
  if ! docker volume inspect "$deny_volume" > /dev/null 2>&1; then
    # With compose's labels, so `docker compose -p $project ... up` adopts it instead of warning.
    docker volume create --label "com.docker.compose.project=$project" \
      --label "com.docker.compose.volume=$BK_DENY_VOLUME" "$deny_volume" > /dev/null
  fi
  docker run --rm -i --network none -v "$deny_volume:/deny" --entrypoint sh "$(bk_tool_image "$project" "$mode")" -c '
    set -eu
    mkdir /tmp/b
    tar -C /tmp/b -xf -
    for f in /deny/deny-list.txt /tmp/b/deny-list.txt; do
      [ -f "$f" ] || continue
      if grep -v -x -E "[0-9a-f]{64}|" "$f" > /dev/null; then echo "$f: a line is not a sha256" >&2; exit 3; fi
    done
    touch /deny/deny-list.txt /tmp/b/deny-list.txt /deny/remove-url-audit.jsonl /tmp/b/remove-url-audit.jsonl
    cat /deny/deny-list.txt /tmp/b/deny-list.txt | { grep . || true; } | sort -u > /deny/.deny-list.new
    awk "NF && !seen[\$0]++" /deny/remove-url-audit.jsonl /tmp/b/remove-url-audit.jsonl > /deny/.audit.new
    chown 10001:10001 /deny /deny/.deny-list.new /deny/.audit.new
    chmod 0644 /deny/.deny-list.new /deny/.audit.new
    mv /deny/.deny-list.new /deny/deny-list.txt
    mv /deny/.audit.new /deny/remove-url-audit.jsonl' < "$deny_tar" 2> "$report/deny-list.log" ||
    { cat "$report/deny-list.log" >&2; bk_die "restoring the deny-list failed (the database was not touched)"; }
  printf 'deny-list (merged into %s)\t%s\n' "$deny_volume" "$(bk_since "$t")" >> "$timings"
fi

# Roles first: the database's owners and grants refer to them. CREATE ROLE becomes create-if-missing (the server's
# own user, and on a fresh main volume the init's roles, already exist); the ALTER ROLE lines then set the
# attributes and password hashes from the backup.
t=$(bk_now)
# shellcheck disable=SC2016 # $do$ is SQL dollar quoting, not a shell expansion
sed -E 's/^CREATE ROLE (.+);$/DO $do$ BEGIN CREATE ROLE \1; EXCEPTION WHEN duplicate_object THEN NULL; END $do$;/' \
  "$backup/postgres/globals.sql" | bk_psql "$project" "$mode" postgres -f - > "$report/globals.log" 2>&1 ||
  { cat "$report/globals.log" >&2; bk_die "restoring the roles failed"; }
printf 'roles (globals.sql)\t%s\n' "$(bk_since "$t")" >> "$timings"

# Then the database: dropped and created again from the dump (--create), so its own settings, owner and grants
# come back too. pg_restore rebuilds every index here, the HNSW one included: this is the slow step.
t=$(bk_now)
bk_psql "$project" "$mode" postgres -c "DROP DATABASE IF EXISTS $BK_DB WITH (FORCE)" > /dev/null
bk_dc "$project" "$mode" exec -T postgres pg_restore -U "$BK_USER" -d postgres --create --exit-on-error \
  < "$backup/postgres/skillforge.dump" > "$report/pg_restore.log" 2>&1 ||
  { tail -20 "$report/pg_restore.log" >&2; bk_die "pg_restore failed (log: $report/pg_restore.log)"; }
printf 'pg_restore (includes the index builds)\t%s\n' "$(bk_since "$t")" >> "$timings"

# Statistics are not in a dump; without them the planner may skip the HNSW index.
t=$(bk_now)
bk_psql "$project" "$mode" "$BK_DB" -c 'ANALYZE' > /dev/null
printf 'ANALYZE\t%s\n' "$(bk_since "$t")" >> "$timings"

if [ "$with_objects" = yes ]; then
  t=$(bk_now)
  bk_s3 "$project" "$mode" restore < "$backup/objects/objects.tar" 2> "$report/objects.log" ||
    { cat "$report/objects.log" >&2; bk_die "restoring the buckets failed"; }
  printf 'objects (s3tool restore)\t%s\n' "$(bk_since "$t")" >> "$timings"
fi

# The proof: the restored fingerprints against the ones taken at backup time.
failed=no
t=$(bk_now)
bk_pg_fingerprint "$project" "$mode" > "$report/postgres-fingerprint.tsv"
# Strict: every line but constraint_text (fingerprint.sql explains why that one is only a note).
if diff <(grep -v $'^constraint_text\t' "$backup/postgres/fingerprint.tsv") \
  <(grep -v $'^constraint_text\t' "$report/postgres-fingerprint.tsv") > "$report/postgres-fingerprint.diff"; then
  bk_say "postgres: the fingerprint matches ($(grep -c $'^table\t' "$report/postgres-fingerprint.tsv") tables, $(grep -vc $'^constraint_text\t' "$report/postgres-fingerprint.tsv") lines)"
else
  bk_say "postgres: the fingerprint DIFFERS (backup <, restore >):"
  head -40 "$report/postgres-fingerprint.diff" >&2
  failed=yes
fi
if ! diff <(grep $'^constraint_text\t' "$backup/postgres/fingerprint.tsv") \
  <(grep $'^constraint_text\t' "$report/postgres-fingerprint.tsv") > "$report/constraint-text.diff"; then
  bk_say "note: $(grep -c '^>' "$report/constraint-text.diff") constraint(s) print differently after the restore but normalise to the same rule; read $report/constraint-text.diff"
fi
if [ "$with_objects" = yes ]; then
  bk_s3 "$project" "$mode" fingerprint | tr -d '\r' | LC_ALL=C sort > "$report/objects-fingerprint.tsv"
  if diff "$backup/objects/fingerprint.tsv" "$report/objects-fingerprint.tsv" > "$report/objects-fingerprint.diff"; then
    bk_say "objects: the fingerprint matches ($(grep -c '^object' "$report/objects-fingerprint.tsv") objects)"
  else
    bk_say "objects: the fingerprint DIFFERS (backup <, restore >):"
    head -40 "$report/objects-fingerprint.diff" >&2
    failed=yes
  fi
else
  bk_say "objects: not restored and not compared (--db-only)"
fi
if [ -f "$deny_tar" ]; then
  # Every key of the backup must be in the target now (it may hold more: removals made after the backup).
  missing="$(docker run --rm -i --network none -v "$(bk_deny_volume "$project"):/deny:ro" --entrypoint sh \
    "$(bk_tool_image "$project" "$mode")" -c 'set -eu; mkdir /tmp/b; tar -C /tmp/b -xf - ./deny-list.txt
      { grep . /tmp/b/deny-list.txt || true; } | sort -u > /tmp/b/keys
      sort -u /deny/deny-list.txt > /tmp/b/now
      comm -23 /tmp/b/keys /tmp/b/now | wc -l' < "$deny_tar" | tr -d '\r ')"
  bk_deny_fingerprint "$project" "$mode" > "$report/deny-list-fingerprint.tsv"
  backup_keys="$(awk -F'\t' '$1 == "keys" { print $2 }' "$backup/scraping/fingerprint.tsv")"
  now_keys="$(awk -F'\t' '$1 == "keys" { print $2 }' "$report/deny-list-fingerprint.tsv")"
  if [ "$missing" = 0 ]; then
    bk_say "deny-list: all $backup_keys key(s) of the backup are in $(bk_deny_volume "$project") ($now_keys there now)"
  else
    bk_say "deny-list: ${missing:-?} key(s) of the backup are MISSING from $(bk_deny_volume "$project")"
    failed=yes
  fi
fi
printf 'verify (fingerprints)\t%s\n' "$(bk_since "$t")" >> "$timings"

column -t -s "$(printf '\t')" "$timings" >&2 || cat "$timings" >&2
[ "$failed" = no ] || bk_die "the restore does not match the backup (report: $report)"
bk_say "restore ok: $project matches $backup$([ "$with_objects" = yes ] || echo " (database only)") (report: $report)"
echo "$report"

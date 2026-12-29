#!/usr/bin/env bash
# Back up the local stack (OPS-12): PostgreSQL (with pgvector), every bucket when the objectstore profile is
# running, and the deny-list of removed URLs when the scraping overlay's volume exists (OPS-09). Read-only on the
# source: pg_dump, pg_dumpall --globals-only, a READ ONLY fingerprint, S3 GETs, a read-only mount of the volume.
# It never starts, stops or changes the project. Runbook: devops/runbooks/backup-restore.md
#
#   bash devops/backup/backup.sh                      # the main project (skillforge); it must be running
#   bash devops/backup/backup.sh -p <project> -o DIR  # another project (the drill's seeded source)
#
# Output (gitignored): backups/<project>-<UTC time>/
#   postgres/skillforge.dump    pg_dump -Fc of the database `skillforge` (schema, data, pgvector, grants)
#   postgres/globals.sql        roles, memberships and their password hashes (pg_dumpall --globals-only)
#   postgres/fingerprint.tsv    what a correct restore must reproduce (devops/backup/fingerprint.sql)
#   postgres/versions.txt       server, pg_dump and extension versions; other databases NOT in this backup
#   objects/objects.tar         every bucket: objects, content types, metadata, lifecycle (s3tool.py backup)
#   objects/fingerprint.tsv     the same for the buckets
#   scraping/deny-list.tar      the volume <project>_scraping-deny-list: deny-list.txt (DE-13, one sha256 per removed
#                               URL) and remove-url-audit.jsonl. Outside the database: without it a restore would let
#                               the crawler fetch removed pages again
#   scraping/fingerprint.tsv    its key count, the sha256 of its sorted keys, its audit line count
#   timings.tsv, SHA256SUMS
set -euo pipefail
BK_NAME=backup
# shellcheck source=devops/backup/lib.sh
. "$(dirname "$0")/lib.sh"

project="$BK_MAIN_PROJECT"
out=""
objects=auto
while [ $# -gt 0 ]; do
  case "$1" in
    -p) project="${2:?-p needs a project}"; shift 2 ;;
    -o) out="${2:?-o needs a directory}"; shift 2 ;;
    --no-objects) objects=no; shift ;;
    -h | --help) sed -n '2,25p' "$0"; exit 0 ;;
    *) bk_die "unknown argument: $1 (see --help)" ;;
  esac
done
bk_valid_project "$project"
bk_require_env
mode="$(bk_mode_for "$project")"
[ -n "$out" ] || out="$BK_ROOT/backups/${project}-$(bk_stamp)"

bk_running "$project" "$mode" postgres ||
  bk_die "$project: postgres is not running. Start it yourself first; a backup never starts or changes a stack"
if [ "$objects" = auto ]; then
  if bk_running "$project" "$mode" objectstore; then objects=yes; else objects=no; fi
fi

umask 077
[ ! -e "$out" ] || bk_die "$out already exists"
mkdir -p "$out/postgres"
timings="$out/timings.tsv"
printf 'step\tseconds\n' > "$timings"
bk_say "backing up project $project into $out"

t=$(bk_now)
bk_dc "$project" "$mode" exec -T postgres pg_dump -U "$BK_USER" -d "$BK_DB" -Fc > "$out/postgres/skillforge.dump"
printf 'pg_dump\t%s\n' "$(bk_since "$t")" >> "$timings"

t=$(bk_now)
bk_dc "$project" "$mode" exec -T postgres pg_dumpall -U "$BK_USER" --globals-only | tr -d '\r' > "$out/postgres/globals.sql"
printf 'pg_dumpall --globals-only\t%s\n' "$(bk_since "$t")" >> "$timings"

t=$(bk_now)
bk_pg_fingerprint "$project" "$mode" > "$out/postgres/fingerprint.tsv"
printf 'fingerprint (postgres)\t%s\n' "$(bk_since "$t")" >> "$timings"

{
  echo "server: $(bk_psql "$project" "$mode" "$BK_DB" -Atc 'SELECT version()' | tr -d '\r')"
  echo "pg_dump: $(bk_dc "$project" "$mode" exec -T postgres pg_dump --version | tr -d '\r')"
  bk_psql "$project" "$mode" "$BK_DB" -Atc "SELECT 'extension: ' || extname || ' ' || extversion FROM pg_extension ORDER BY 1" | tr -d '\r'
  bk_psql "$project" "$mode" "$BK_DB" -Atc "SELECT 'NOT IN THIS BACKUP, database: ' || datname FROM pg_database WHERE NOT datistemplate AND datname NOT IN ('postgres', '$BK_DB') ORDER BY 1" | tr -d '\r'
} > "$out/postgres/versions.txt"
if grep -q '^NOT IN THIS BACKUP' "$out/postgres/versions.txt"; then
  bk_say "WARNING: other databases exist and are not backed up:"
  grep '^NOT IN THIS BACKUP' "$out/postgres/versions.txt" | sed 's/^/  /' >&2
fi

if [ "$objects" = yes ]; then
  mkdir -p "$out/objects"
  t=$(bk_now)
  bk_s3 "$project" "$mode" backup > "$out/objects/objects.tar"
  printf 'objects (s3tool backup)\t%s\n' "$(bk_since "$t")" >> "$timings"
  t=$(bk_now)
  bk_s3 "$project" "$mode" fingerprint | tr -d '\r' | LC_ALL=C sort > "$out/objects/fingerprint.tsv"
  printf 'fingerprint (objects)\t%s\n' "$(bk_since "$t")" >> "$timings"
else
  bk_say "no objectstore running in $project: buckets not backed up"
fi

deny_volume="$(bk_deny_volume "$project")"
if docker volume inspect "$deny_volume" > /dev/null 2>&1; then
  mkdir -p "$out/scraping"
  t=$(bk_now)
  docker run --rm --network none -v "$deny_volume:/deny:ro" --entrypoint tar "$(bk_tool_image "$project" "$mode")" \
    -C /deny -cf - . > "$out/scraping/deny-list.tar"
  bk_deny_fingerprint "$project" "$mode" > "$out/scraping/fingerprint.tsv"
  printf 'deny-list (scraping volume)\t%s\n' "$(bk_since "$t")" >> "$timings"
  bk_say "deny-list: $(awk -F'\t' '$1 == "keys" { print $2 }' "$out/scraping/fingerprint.tsv") removed URL(s) backed up"
else
  bk_say "no volume $deny_volume (the scraping overlay was never started here): no deny-list to back up"
fi

sums="$(cd "$out" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum)"
printf '%s\n' "$sums" > "$out/SHA256SUMS"
bk_say "done: $(du -sh "$out" | cut -f1) in $out"
column -t -s "$(printf '\t')" "$timings" >&2 || cat "$timings" >&2
echo "$out"

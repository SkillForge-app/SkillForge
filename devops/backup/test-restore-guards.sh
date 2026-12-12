#!/usr/bin/env bash
# Self-test for restore.sh's guards (runbook: devops/runbooks/backup-restore.md). It runs the real restore.sh and
# lib.sh in a temporary copy of the repo layout against a fake `docker`, so no container, volume or bucket is
# touched and no Docker is needed (CI runs it in repo-checks). Each case checks the exit status and the message,
# and, for every refusal, that nothing was written: no roles, no DROP DATABASE, no pg_restore, no bucket restore.
#
#   bash devops/backup/test-restore-guards.sh
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
root="$tmp/root"
mkdir -p "$root/devops/backup" "$tmp/bin"
cp "$here/restore.sh" "$here/lib.sh" "$here/fingerprint.sql" "$root/devops/backup/"
: > "$root/.env"

# The fake docker. State comes from the environment of each case:
#   FAKE_RUNNING  services with a running container        FAKE_VOLUMES  volumes that exist
#   FAKE_BUCKETS  what s3tool check-empty answers: empty | full | old-image
#   FAKE_LOG      every call, one per line (with what psql read on stdin, for the writes)
cat > "$tmp/bin/docker" <<'FAKE'
#!/usr/bin/env bash
set -euo pipefail
printf 'docker %s\n' "$*" >> "$FAKE_LOG"
if [ "$1" = volume ] && [ "$2" = inspect ]; then
  case " $FAKE_VOLUMES " in *" $3 "*) exit 0 ;; *) exit 1 ;; esac
fi
if [ "$1" = inspect ]; then # a container's volumes; ids are <project>.<service>
  id="${!#}"
  case "${id#*.}" in postgres) echo "${id%%.*}_pgdata" ;; objectstore) echo "${id%%.*}_objectdata" ;; esac
  exit 0
fi
[ "$1" = compose ] || { echo "fake docker: unexpected call: $*" >&2; exit 99; }
shift
project=""
while [ $# -gt 0 ]; do
  case "$1" in
    -p) project="$2"; shift 2 ;;
    --project-directory | -f | --profile) shift 2 ;;
    *) break ;;
  esac
done
cmd="$1"
shift
case "$cmd" in
  up) exit 0 ;;
  ps) # ps -q [--status running] <service>
    service="${!#}"
    if [ "$2" = --status ]; then case " $FAKE_RUNNING " in *" $service "*) ;; *) exit 0 ;; esac; fi
    echo "$project.$service" ;;
  exec) # exec -T postgres psql|pg_restore ...: no table holds data, the fingerprint is empty
    input="$(cat)"
    case "$input" in *'CREATE ROLE'*) echo "write: roles (globals.sql)" >> "$FAKE_LOG" ;; esac ;;
  run) # run --rm -T --no-deps objectstore-init <command>
    cat > /dev/null
    case "${!#}" in
      check-empty)
        case "$FAKE_BUCKETS" in
          empty) echo "s3tool: empty: 3 buckets, no objects" >&2 ;;
          full) echo "s3tool: not empty: skillforge-raw, skillforge-clean (of 3 buckets)" >&2; exit 3 ;;
          old-image) echo "s3tool: usage: s3tool.py {init|smoke|backup|restore|fingerprint} | sample <count>" >&2; exit 2 ;;
        esac ;;
      restore | fingerprint) ;;
      *) echo "fake docker: unexpected s3tool command: ${!#}" >&2; exit 99 ;;
    esac ;;
  *) echo "fake docker: unexpected compose command: $cmd" >&2; exit 99 ;;
esac
FAKE
chmod +x "$tmp/bin/docker"

# Two backups: with and without the buckets. Empty fingerprints, so a restore that gets through compares equal.
make_backup() {
  local dir="$tmp/$1"
  mkdir -p "$dir/postgres"
  echo "CREATE ROLE skillforge_ai_reader;" > "$dir/postgres/globals.sql"
  echo "fake dump" > "$dir/postgres/skillforge.dump"
  : > "$dir/postgres/fingerprint.tsv"
  if [ "$2" = yes ]; then
    mkdir -p "$dir/objects"
    echo "fake tar" > "$dir/objects/objects.tar"
    : > "$dir/objects/fingerprint.tsv"
  fi
  (cd "$dir" && find . -type f | LC_ALL=C sort | xargs sha256sum > "$tmp/sums" && mv "$tmp/sums" SHA256SUMS)
}
make_backup with-objects yes
make_backup db-only no

passed=0
failed=0
# run_case <name> <expected exit> <expected message> <writes: none|some> <env...> -- <restore.sh args...>
run_case() {
  local name="$1" want_rc="$2" want_msg="$3" writes="$4" rc=0
  shift 4
  local envs=()
  while [ "$1" != -- ]; do envs+=("$1"); shift; done
  shift
  : > "$tmp/docker.log"
  env FAKE_RUNNING="" FAKE_VOLUMES="" FAKE_BUCKETS=empty "${envs[@]}" FAKE_LOG="$tmp/docker.log" \
    PATH="$tmp/bin:$PATH" bash "$root/devops/backup/restore.sh" "$@" < /dev/null > "$tmp/out" 2>&1 || rc=$?
  local problems=()
  [ "$rc" = "$want_rc" ] || problems+=("exit $rc, wanted $want_rc")
  grep -qF -- "$want_msg" "$tmp/out" || problems+=("no message: $want_msg")
  local wrote=none
  grep -qE 'DROP DATABASE|pg_restore|^write: |objectstore-init restore$' "$tmp/docker.log" && wrote=some
  [ "$wrote" = "$writes" ] || problems+=("writes: $wrote, wanted $writes")
  if [ ${#problems[@]} -eq 0 ]; then
    passed=$((passed + 1))
    echo "ok    $name"
  else
    failed=$((failed + 1))
    echo "FAIL  $name: ${problems[*]}"
    sed 's/^/        out: /' "$tmp/out"
    sed 's/^/        log: /' "$tmp/docker.log"
  fi
}
# The fake log's line number of the first call matching a pattern (empty if none).
line_of() { grep -nE -- "$1" "$tmp/docker.log" | head -1 | cut -d: -f1 || true; }
# check_that <name> <command...>: one more check on the last case; `not` in front inverts it.
not() { ! "$@"; }
check_that() {
  local name="$1"
  shift
  if "$@"; then
    passed=$((passed + 1))
    echo "ok    $name"
  else
    failed=$((failed + 1))
    echo "FAIL  $name"
  fi
}

wo="$tmp/with-objects"
db="$tmp/db-only"
main=(-p skillforge --into-main)
scratch=(-p skillforge-guardtest)

echo "1. A backup without objects.tar is refused unless --db-only"
run_case "scratch: refused" 1 "has no objects/objects.tar" none -- "${scratch[@]}" "$db"
check_that "scratch: refused before any docker call" test ! -s "$tmp/docker.log"
run_case "main: refused" 1 "pass --db-only to restore the database alone" none \
  FAKE_RUNNING="postgres objectstore" -- "${main[@]}" "$db"
run_case "--keep-buckets without --db-only: refused" 1 "--keep-buckets is only for --db-only" none \
  -- "${scratch[@]}" --keep-buckets "$wo"
run_case "scratch --db-only, no objectstore volume: restored" 0 "restore ok" some -- "${scratch[@]}" --db-only "$db"
check_that "... and it says database only" grep -qF "(database only)" "$tmp/out"
run_case "scratch --db-only with an objects.tar: buckets not restored" 0 "objects: not restored and not compared" some \
  -- "${scratch[@]}" --db-only "$wo"
check_that "... and s3tool restore was not run" not grep -q 'objectstore-init restore$' "$tmp/docker.log"

echo "2. Into main: the buckets are checked before the database is touched"
run_case "main --db-only, buckets hold objects: refused" 1 "the buckets already hold objects" none \
  FAKE_RUNNING="postgres objectstore" FAKE_BUCKETS=full -- "${main[@]}" --db-only "$db"
run_case "main --db-only, objectstore stopped but its volume exists: refused" 1 "its volume skillforge_objectdata exists" none \
  FAKE_RUNNING="postgres" FAKE_VOLUMES="skillforge_pgdata skillforge_objectdata" -- "${main[@]}" --db-only "$db"
run_case "main --db-only, buckets empty: on to the confirmation, nothing written" 1 "needs a terminal" none \
  FAKE_RUNNING="postgres objectstore" FAKE_BUCKETS=empty -- "${main[@]}" --db-only "$db"
run_case "main --db-only, no objectstore volume: on to the confirmation" 1 "needs a terminal" none \
  FAKE_RUNNING="postgres" FAKE_VOLUMES="skillforge_pgdata" -- "${main[@]}" --db-only "$db"
run_case "main --db-only --keep-buckets, buckets hold objects: on to the confirmation" 1 "needs a terminal" none \
  FAKE_RUNNING="postgres objectstore" FAKE_BUCKETS=full -- "${main[@]}" --db-only --keep-buckets "$db"
check_that "... and the buckets were not checked" not grep -q 'check-empty$' "$tmp/docker.log"
run_case "main with objects.tar, buckets hold objects: refused" 1 "the buckets already hold objects" none \
  FAKE_RUNNING="postgres objectstore" FAKE_BUCKETS=full -- "${main[@]}" "$wo"
run_case "main, S3 tools image without check-empty: refused" 1 "could not check the buckets" none \
  FAKE_RUNNING="postgres objectstore" FAKE_BUCKETS=old-image -- "${main[@]}" --db-only "$db"

echo "3. Scratch with objects.tar: the same check, before the database"
run_case "scratch, buckets hold objects: refused" 1 "the buckets already hold objects" none \
  FAKE_BUCKETS=full -- "${scratch[@]}" "$wo"
run_case "scratch, buckets empty: restored" 0 "restore ok" some FAKE_BUCKETS=empty -- "${scratch[@]}" "$wo"
check="$(line_of 'check-empty$')"
drop="$(line_of 'DROP DATABASE')"
check_that "... and the buckets were checked (call ${check:-none}) before DROP DATABASE (call ${drop:-none})" \
  test "${check:-0}" -gt 0 -a "${drop:-0}" -gt "${check:-0}"

echo "restore guards self-test: $passed passed, $failed failed"
[ "$failed" = 0 ]

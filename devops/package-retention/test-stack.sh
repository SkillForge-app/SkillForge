#!/usr/bin/env bash
# The package retention job on a THROWAWAY stack: its own compose project, image tag, ports, secrets and volumes,
# removed at the end (KEEP=1 keeps them). Postgres with Backend's real schema (its migrations at a pinned commit) and
# Backend's own grant (its backend/scripts/retention_permissions.sql, run by package-retention-backend-grant), the
# SeaweedFS object store, the job's role and S3 identity, Backend's own marking worker (`python -m
# backend.app.services.retention_worker`, through the job's `mark` step in Backend's image, as
# package-retention-mark-schedule runs it) and Backend's own set_retention_hold, then the job, dry run and --apply.
#
#   bash devops/package-retention/test-stack.sh            -> devops/package-retention/out/test/ (results.txt, *.jsonl)
#
# What it checks (each a PASS/FAIL line):
#   - without Backend's EXECUTE grant the job deletes nothing and exits 1, and the mark step marks nothing and exits 1;
#     package-retention-backend-grant runs Backend's SQL after db-init (exit 0, granted), again with the same result
#     (idempotent); db-init keeps the grant; the role reads skills' id, taken_down_at and retention_hold only and can
#     write no table or column; without the function itself (a Backend before #146) the job, the mark step and the
#     grant step skip (exit 0, nothing deleted, marked or granted);
#   - without the ledger bucket (a branch without #120), the job deletes nothing and exits 1;
#   - 5 versions: Backend marks nothing, nothing to delete; a dry run never changes a bucket or a row;
#   - the grace is presigned-link TTL + margin (default 900 + 300 s), logged on the first line; a longer one from the
#     environment keeps a due row waiting; margin 0, a negative TTL or a sum under Backend's 15 minutes: exit 1,
#     nothing read or deleted, and the schedule refuses to start;
#   - version 6: Backend marks version 1, and the job waits out the 20 minutes; then it deletes version 1 (every
#     platform) and reports each attempt, and the rows are `deleted`; a version in use is kept;
#   - a takedown: within Backend's 30 days Backend marks nothing and the job keeps every version; past them Backend
#     marks every version (in use too) and the job deletes them;
#   - missing metadata: Backend's worker skips the version (retention and takedown) and goes on with the others; the
#     job holds that version only (retention_metadata_incomplete) and deletes the skill's other marked versions;
#   - a marked version the rule keeps is held, not deleted, not reported; a marked row whose object is already gone is
#     reported deleted; the ledger is untouched by every run;
#   - a hold set (Backend's set_retention_hold) after marking: nothing deleted or reported, and Backend marks nothing
#     more of the skill; cleared, the job deletes; a hold set while the job waits for Backend's lock: every key of that
#     skill skipped on the re-check, nothing reported;
#   - two jobs racing on Backend's lock over the same rows: each key deleted and reported once, skipped by the other;
#   - end to end: the marking schedule runs Backend's worker, then the deletion schedule deletes and reports;
#   - marking is off by default and needs two switches on, ours (PACKAGE_RETENTION_MARKING_APPLY) and Backend's
#     (RETENTION_MARKING_ENABLED): with either off the mark step and the marking schedule log one marking_disabled line
#     naming it, exit 0 and mark nothing; Backend's own worker, run directly with its switch off, marks nothing; any
#     value but true or false in either refuses both schedules;
#   - --max-deletes refuses the whole run; the schedule is a dry run unless PACKAGE_RETENTION_APPLY=true, refuses any
#     other value and a marking time less than the grace before it, and both schedules are healthy after `up`;
#   - the job's key and role are refused every write and every read they don't need, and Backend's function refuses
#     what it should (read-only transaction, an active package, a conflicting attempt_id) and is idempotent.
#
# Needs bash, Docker with compose v2, python3 (or python), git. On Windows, Git Bash.
#   PACKAGE_RETENTION_TEST_PROJECT   compose project (default skillforge-pkgret-test)
#   SKILLFORGE_IMAGE_TAG             image tag for the images it builds (default pkgret-test; never `local`)
#   BACKEND_REF                      Backend commit whose migrations, grant, marking worker and hold it uses (default:
#                                    #156's head, 57b8fb9, a draft; the deployment's Backend is not pinned by this)
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
HERE=devops/package-retention
OUT="${HERE}/out/test"
PROJECT="${PACKAGE_RETENTION_TEST_PROJECT:-skillforge-pkgret-test}"
BACKEND_REF="${BACKEND_REF:-57b8fb9760a49e8480f55af2e4309e3c9ab1bedf}"
export SKILLFORGE_IMAGE_TAG="${SKILLFORGE_IMAGE_TAG:-pkgret-test}"
[ "${SKILLFORGE_IMAGE_TAG}" != local ] || { echo "test-stack: SKILLFORGE_IMAGE_TAG=local would overwrite the shared images" >&2; exit 2; }
# .env.example's local values, never the user's .env; ports nothing else uses.
export COMPOSE_ENV_FILES=.env.example POSTGRES_PORT="${POSTGRES_PORT:-25439}" S3_PORT="${S3_PORT:-29019}"
export PACKAGE_RETENTION_SECRETS_DIR="./${OUT}/secrets"
export COMPOSE_PROJECT_NAME="${PROJECT}"
# The schedules `up` starts must not fire during the test: their times 12 hours from now (marking 30 minutes first).
hour=$(( (10#$(date -u +%H) + 12) % 24 ))
PACKAGE_RETENTION_MARK_AT="$(printf '%02d:00' "${hour}")"
PACKAGE_RETENTION_AT="$(printf '%02d:30' "${hour}")"
export PACKAGE_RETENTION_MARK_AT PACKAGE_RETENTION_AT
ROOT="$(pwd -W 2> /dev/null || pwd)"

env_value() { grep -E "^$1=" .env.example | head -n 1 | cut -d= -f2-; }
PG_PASSWORD="$(env_value POSTGRES_PASSWORD)"
S3_ADMIN="$(env_value S3_ACCESS_KEY)"
S3_ADMIN_SECRET="$(env_value S3_SECRET_KEY)"

py() {
  if command -v python3 > /dev/null 2>&1 && python3 -c 'import sys' > /dev/null 2>&1; then python3 "$@"; else python "$@"; fi
}
compose() { docker compose -p "${PROJECT}" -f compose.yaml -f compose.package-retention.yaml "$@"; }

PASS=0
FAIL=0
pass() { printf 'PASS  %s\n' "$*" | tee -a "${OUT}/results.txt" >&2; PASS=$((PASS + 1)); }
fail() { printf 'FAIL  %s\n' "$*" | tee -a "${OUT}/results.txt" >&2; FAIL=$((FAIL + 1)); }
check() { if [ "$2" = "$3" ]; then pass "$1"; else fail "$1: expected [$3], got [$2]"; fi; }
note() { printf -- '--    %s\n' "$*" | tee -a "${OUT}/results.txt" >&2; }

cleanup() {
  if [ "${KEEP:-0}" = 1 ]; then
    note "KEEP=1: project ${PROJECT} left running (docker compose -p ${PROJECT} down -v to remove it)"
  else
    compose --profile '*' down -v --remove-orphans > "${OUT}/down.log" 2>&1 || true
  fi
}

# ------------------------------------------------------------------ helpers
FIXTURE="${ROOT}/${HERE}/stack_fixture.py:/fixture/stack_fixture.py:ro"
LETTERS=ABCDEFGH
# The fixture as the database owner and the admin S3 key: seeding and looking.
admin() {
  compose run --rm --no-deps -T --entrypoint python -v "${FIXTURE}" \
    -e DATABASE_URL="postgresql://skillforge:${PG_PASSWORD}@postgres:5432/skillforge" \
    -e S3_ACCESS_KEY="${S3_ADMIN}" -e S3_SECRET_KEY="${S3_ADMIN_SECRET}" \
    package-retention /fixture/stack_fixture.py "$@"
}
# The job, as compose runs it (its own key and role). Prints its exit code; output in OUT/<name>.jsonl.
job() {
  local name="$1" rc=0
  shift
  compose run --rm --no-deps -T package-retention "$@" > "${OUT}/${name}.jsonl" 2> "${OUT}/${name}.stderr" || rc=$?
  echo "${rc}"
}
# The job with extra environment: job_env <name> <VAR=value[,VAR=value...]> <args...>. Prints its exit code.
job_env() {
  local name="$1" e rc=0
  local -a flags=() vars=()
  IFS=, read -r -a vars <<< "$2"
  shift 2
  for e in "${vars[@]}"; do flags+=(-e "${e}"); done
  compose run --rm --no-deps -T "${flags[@]}" package-retention "$@" > "${OUT}/${name}.jsonl" 2> "${OUT}/${name}.stderr" \
    || rc=$?
  echo "${rc}"
}
# Fields of a run's first line of one kind, as JSON values separated by spaces: field <name> <what> <field...>
field() { py -c 'import json, sys
lines = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.startswith("{")]
first = next((l for l in lines if l.get("what") == sys.argv[2]), {})
print(" ".join(json.dumps(first.get(f)) for f in sys.argv[3:]), end="")' "${OUT}/$1.jsonl" "${@:2}"; }
# The kinds of a run's lines, in order, comma-separated.
whats() { py -c 'import json, sys
print(",".join(json.loads(l).get("what", "?") for l in open(sys.argv[1], encoding="utf-8") if l.startswith("{")), end="")' \
  "${OUT}/$1.jsonl"; }
# Backend's grant step, as compose runs it after db-init. Prints its exit code; output in OUT/<name>.log.
backend_grant() {
  local rc=0
  compose --profile package-retention run --rm --no-deps -T package-retention-backend-grant > "${OUT}/$1.log" 2>&1 || rc=$?
  echo "${rc}"
}
# What Backend's SQL sets: the function's owner and ACL, and the table and column ACLs of the tables it grants on.
grants() {
  owner_sql "SELECT 'function' AS what, proowner::regrole::text AS owner, proacl::text AS acl FROM pg_proc
             WHERE oid = to_regprocedure('public.report_package_deletion(uuid, uuid, text)')
             UNION ALL SELECT relname, relowner::regrole::text, relacl::text FROM pg_class
             WHERE relname IN ('packages', 'package_deletion_reports', 'skills') AND relnamespace = 'public'::regnamespace
             UNION ALL SELECT c.relname || '.' || a.attname, '', a.attacl::text FROM pg_attribute a
             JOIN pg_class c ON c.oid = a.attrelid AND c.relnamespace = 'public'::regnamespace
             WHERE c.relname IN ('packages', 'package_deletion_reports', 'skills') AND a.attacl IS NOT NULL ORDER BY 1"
}
skill() {
  local i="${LETTERS%%"$1"*}"
  [ "${#i}" -lt "${#LETTERS}" ] || { echo "test-stack: no skill $1" >&2; return 1; }
  printf '5c111000-0000-4000-8000-00000000000%s' "$(( ${#i} + 1 ))"
}
# The versions of a skill in the packages bucket that have BOTH platforms, e.g. "2 3 4 5 6"; "-" when none.
versions() {
  admin keys skillforge-packages "$(skill "$1")/" | py -c '
import sys, collections
seen = collections.defaultdict(set)
for line in sys.stdin:
    parts = line.strip().split("/")
    if len(parts) == 4: seen[int(parts[1])].add(parts[2])
full = sorted(v for v, p in seen.items() if p >= {"claude_code", "codex"})
odd = sorted(v for v, p in seen.items() if p < {"claude_code", "codex"})
print(" ".join(map(str, full)) or "-", end="")
print(" (half: %s)" % odd if odd else "", end="")
'
}
# A field of the job's (or the mark step's) summary line, as JSON.
summary() { py -c 'import json, sys
lines = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.startswith("{")]
s = [l for l in lines if l.get("what") in ("summary", "mark_summary")]
v = s[-1] if s else {}
for part in sys.argv[2].split("."): v = v.get(part) if isinstance(v, dict) else None
print(json.dumps(v, sort_keys=True), end="")' "${OUT}/$1.jsonl" "$2"; }
# The keys of a run's lines of the given kinds (default: what it planned to delete), as "<skill letter> v<version>
# <reason>", sorted, unique, comma-separated. `planned NAME reported` gives "<letter> v<version> <result>" instead,
# `planned NAME marked` "<letter> v<version>", `planned NAME skipped_on_recheck` "<letter> v<version> <why>".
planned() { py -c 'import json, sys
ids = {"5c111000-0000-4000-8000-00000000000%d" % n: c for n, c in enumerate("ABCDEFGH", 1)}
whats = sys.argv[2:] or ["delete", "would_delete"]
out = set()
for l in open(sys.argv[1], encoding="utf-8"):
    if not l.startswith("{"): continue
    e = json.loads(l)
    if e.get("what") in whats:
        s, v, p, _ = e["key"].split("/")
        tail = e.get("result") if e["what"] == "reported" else e.get("why") or e.get("reason", "")
        out.add(("%s v%s %s" % (ids.get(s, s), v, tail or "")).strip())
print(",".join(sorted(out)), end="")' "${OUT}/$1.jsonl" "${@:2}"; }
# Backend's marking worker through the job's `mark` step (package_retention.py mark, in Backend's image with Backend's
# DATABASE_URL), as package-retention-mark-schedule runs it with both switches on (PACKAGE_RETENTION_MARKING_APPLY and
# Backend's RETENTION_MARKING_ENABLED), committed.
# Prints its exit code. OUT/mark-<name>.jsonl: the step's lines (`marked` per key, `mark_summary` with the count);
# OUT/mark-<name>.stderr: Backend's warnings.
backend_mark() {
  local rc=0
  compose --profile package-retention run --rm --no-deps -T -e PACKAGE_RETENTION_MARKING_APPLY=true \
    -e RETENTION_MARKING_ENABLED=true package-retention-mark-schedule mark \
    > "${OUT}/mark-$1.jsonl" 2> "${OUT}/mark-$1.stderr" || rc=$?
  echo "${rc}"
}
marked_count() { summary "mark-$1" marked; }
# Backend's own set_retention_hold (its code at BACKEND_REF, in the migrate image), as the admin, committed:
# backend_hold <skill letter> true|false. Output in OUT/hold-<letter>-<value>.log.
backend_hold() {
  compose --profile api run --rm --no-deps -T migrate python -c '
import sys, uuid
from backend.app.db.models import User
from backend.app.db.session import SessionLocal
from backend.app.services.retention_hold import set_retention_hold
on = sys.argv[2] == "true"
with SessionLocal() as db:
    admin = db.get(User, uuid.UUID("00000000-0000-4000-8000-0000000000ad"))
    skill = set_retention_hold(db, uuid.UUID(sys.argv[1]), admin, retention_hold=on, reason="retention test" if on else None)
    db.commit()
    print("retention_hold", skill.retention_hold)' "$(skill "$1")" "$2" > "${OUT}/hold-$1-$2.log" 2>&1
}
# One SQL statement as the database owner (the throwaway stack's postgres); owner_value prints the bare value.
owner_sql() { compose exec -T postgres psql -U skillforge -d skillforge -v ON_ERROR_STOP=1 --no-psqlrc -q -c "$1"; }
owner_value() {
  compose exec -T postgres psql -U skillforge -d skillforge -v ON_ERROR_STOP=1 --no-psqlrc -q -t -A -c "$1" | tr -d '\r'
}
# How many package rows are pending_deletion.
pending_rows() { owner_value "SELECT count(*) FROM packages WHERE deletion_status = 'pending_deletion'"; }
held() { py -c 'import json, sys
ids = {"5c111000-0000-4000-8000-00000000000%d" % n: c for n, c in enumerate("ABCDEFGH", 1)}
print(",".join(sorted("%s %s" % (ids.get(e["skill_id"], e["skill_id"]), e["reason"]) for e in
      (json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.startswith("{")) if e.get("what") == "held")), end="")' \
  "${OUT}/$1.jsonl"; }
# The notes of a protected skill (a hold, or a takedown in its 30 days): "<letter> <reason> <marked rows skipped>".
protected() { py -c 'import json, sys
ids = {"5c111000-0000-4000-8000-00000000000%d" % n: c for n, c in enumerate("ABCDEFGH", 1)}
out = sorted("%s %s %d" % (ids.get(e["skill_id"], e["skill_id"]), e["reason"], len(e["skipped_marked"])) for e in
      (json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.startswith("{"))
      if e.get("what") == "note" and "skipped_marked" in e)
print(",".join(out), end="")' "${OUT}/$1.jsonl"; }
snap() { admin snapshot > "${OUT}/snapshot-$1.json"; }
# Two snapshots compared: all buckets, or one bucket's objects only.
same() { py -c 'import json, sys
a, b = (json.load(open(f, encoding="utf-8")) for f in sys.argv[1:3])
pre = sys.argv[3]
a = {k: v for k, v in a.items() if k.startswith(pre)}
b = {k: v for k, v in b.items() if k.startswith(pre)}
print("same" if a == b else "differ: %d vs %d objects" % (len(a), len(b)), end="")' \
  "${OUT}/snapshot-$1.json" "${OUT}/snapshot-$2.json" "${3:-}"; }
count_in() { py -c 'import json, sys; print(sum(1 for k in json.load(open(sys.argv[1], encoding="utf-8")) if k.startswith(sys.argv[2])), end="")' \
  "${OUT}/snapshot-$1.json" "$2"; }
# What the job's role may read in skills, and how many tables or columns it may write (must be 0).
SQL_ROLE_SKILLS="SELECT string_agg(a.attname, ',' ORDER BY a.attname) FROM pg_attribute a
  WHERE a.attrelid = 'public.skills'::regclass AND a.attnum > 0 AND NOT a.attisdropped
    AND has_column_privilege('skillforge_package_retention', a.attrelid, a.attnum, 'SELECT')"
SQL_ROLE_WRITES="SELECT count(*) FROM pg_class c
  WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p', 'v', 'm')
    AND (has_table_privilege('skillforge_package_retention', c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE')
      OR has_any_column_privilege('skillforge_package_retention', c.oid, 'INSERT, UPDATE'))"
# Starts the fixture's lock_then in the background (OUT/<name>.log), sets LOCK_PID, and returns once it holds
# Backend's lock: lock_holder <name> <lock_then args...>
lock_holder() {
  local name="$1" i
  shift
  admin lock_then "$@" > "${OUT}/${name}.log" 2>&1 &
  LOCK_PID=$!
  for i in $(seq 1 120); do
    [ "$(owner_value "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND classid = 0 AND objid = 140014
                      AND objsubid = 1 AND granted")" = 1 ] && return 0
    sleep 1
  done
  note "${name}: the fixture never took the lock (${OUT}/${name}.log)"
  return 1
}

# ------------------------------------------------------------------ the stack
rm -rf "${OUT}"
mkdir -p "${OUT}"
trap cleanup EXIT
note "project ${PROJECT}, images :${SKILLFORGE_IMAGE_TAG}, Backend ${BACKEND_REF}, schedules ${PACKAGE_RETENTION_MARK_AT}/${PACKAGE_RETENTION_AT} UTC"
compose --profile '*' down -v --remove-orphans > /dev/null 2>&1 || true
bash "${HERE}/package-retention.sh" secrets 2> "${OUT}/secrets.log"

# Backend's schema: its own migrations at BACKEND_REF, exported (git archive) into .demo/ (gitignored).
src=.demo/pkgret-src
if [ "$(cat "${src}/backend.ref" 2> /dev/null)" != "${BACKEND_REF}" ]; then
  git cat-file -e "${BACKEND_REF}^{commit}" 2> /dev/null || git fetch --quiet --no-tags --depth=1 origin "${BACKEND_REF}"
  rm -rf "${src}" && mkdir -p "${src}"
  git archive "${BACKEND_REF}" backend | tar -x -C "${src}"
  echo "${BACKEND_REF}" > "${src}/backend.ref"
fi
export SKILLFORGE_BACKEND_SRC="./${src}/backend"
note "building migrate (Backend ${BACKEND_REF}) and package-retention"
step() {  # step <log name> <command...>: stops the test, pointing at the log, if the command fails
  local name="$1"
  shift
  "$@" > "${OUT}/${name}.log" 2>&1 || { tail -n 20 "${OUT}/${name}.log" >&2; note "${name} failed (${OUT}/${name}.log)"; exit 1; }
}
step build-migrate compose --profile api build migrate
step build-job compose --profile package-retention-run build package-retention
step up compose --profile objectstore up -d --wait postgres objectstore
step objectstore-init compose --profile objectstore run --rm --no-deps -T objectstore-init
step migrate compose --profile api run --rm --no-deps -T migrate
rc=0
compose --profile package-retention run --rm --no-deps -T package-retention-db-init > "${OUT}/db-init.log" 2>&1 || rc=$?
compose --profile package-retention run --rm --no-deps -T package-retention-s3-init > "${OUT}/s3-init.log" 2>&1 || rc=$((rc + 10))
check "the role and the S3 identity are set up (db-init and s3-init exit 0)" "${rc}" "0"
[ "${rc}" = 0 ] || exit 1
check "db-init says Backend's grant is not there yet" "$(grep -c 'report_package_deletion: NOT GRANTED YET' "${OUT}/db-init.log")" "1"

# ------------------------------------------------------------------ Backend's grant (its retention_permissions.sql)
rc="$(job 0-no-grant run --apply)"
check "0. without Backend's EXECUTE grant: exit 1, nothing deleted" \
  "${rc} $(summary 0-no-grant nothing_deleted) $(grep -c 'retention_permissions.sql' "${OUT}/0-no-grant.jsonl")" "1 true 1"
rc="$(backend_mark 0-no-grant)"
check "0. without Backend's EXECUTE grant, the mark step runs no worker: exit 1, nothing marked" \
  "${rc} $(whats mark-0-no-grant) $(summary mark-0-no-grant nothing_marked)" \
  "1 mark_start,mark_refused,mark_summary true"
rc="$(backend_grant backend-grant)"
check "package-retention-backend-grant runs Backend's retention_permissions.sql after db-init (exit 0, granted)" \
  "${rc} $(grep -c '^package-retention-backend-grant: granted' "${OUT}/backend-grant.log")" "0 1"
grants > "${OUT}/grants-1.txt"
rc="$(backend_grant backend-grant-2)"
grants > "${OUT}/grants-2.txt"
check "package-retention-backend-grant again: exit 0, granted, the same rights (idempotent)" \
  "${rc} $(grep -c '^package-retention-backend-grant: granted' "${OUT}/backend-grant-2.log") $(
    cmp -s "${OUT}/grants-1.txt" "${OUT}/grants-2.txt" && echo same)" "0 1 same"
check "Backend's SQL made skillforge_retention_owner the function's owner" \
  "$(grep -c 'function.*skillforge_retention_owner' "${OUT}/grants-1.txt")" "1"
rc=0
compose --profile package-retention run --rm --no-deps -T package-retention-db-init > "${OUT}/db-init-2.log" 2>&1 || rc=$?
check "db-init again keeps Backend's grant (exit 0, execute)" \
  "${rc} $(grep -c "report_package_deletion: execute (Backend's grant)" "${OUT}/db-init-2.log")" "0 1"
check "the role reads skills' id, taken_down_at and retention_hold only, and can write no table or column" \
  "$(owner_value "${SQL_ROLE_SKILLS}") $(owner_value "${SQL_ROLE_WRITES}")" "id,retention_hold,taken_down_at 0"

# ------------------------------------------------------------------ 0. no ledger bucket: nothing deleted
if admin keys skillforge-ledger > /dev/null 2>&1; then
  note "0. skipped: the ledger bucket exists already (objectstore-init makes it once #120 is merged)"
else
  rc="$(job 0-no-ledger run --apply)"
  check "0. no ledger bucket: exit 1, nothing deleted" "${rc} $(summary 0-no-ledger nothing_deleted)" "1 true"
fi

# ------------------------------------------------------------------ 1. five versions
admin seed1 > "${OUT}/seed1.log"
rc="$(backend_mark 1)"
check "1. five versions: Backend's worker marks nothing (exit 0)" "${rc} $(marked_count 1)" "0 0"
snap 1a
rc="$(job 1-dry run)"
snap 1b
check "1. five versions, dry run: exit 0, nothing planned" "${rc} $(planned 1-dry)" "0 "
check "1. the dry run changed no bucket" "$(same 1a 1b)" "same"
rc="$(job 1-apply run --apply)"
check "1. five versions, --apply: exit 0, nothing deleted or reported" \
  "${rc} $(summary 1-apply deleted) $(summary 1-apply reported)" "0 0 0"
check "1. A keeps versions 1-5" "$(versions A)" "1 2 3 4 5"

# ------------------------------------------------------------------ 2. version 6, a version in use, a takedown
admin seed2 > "${OUT}/seed2.log"
rc="$(backend_mark 2)"
check "2. Backend's worker marks A v1 and C v2 (4 rows), not B (taken down today)" \
  "${rc} $(marked_count 2) $(planned mark-2 marked)" "0 4 A v1,C v2"
snap 2a
rc="$(job 2-grace run --apply)"
check "2. the first line is the effective grace: TTL 900 + margin 300 = 1200 s" \
  "$(whats 2-grace | cut -d, -f1) $(field 2-grace start grace_seconds grace presign_ttl_seconds grace_margin_seconds)" \
  'start 1200 "0:20:00" 900 300'
check "2. within the 20 minutes: exit 0, nothing deleted or reported" \
  "${rc} $(summary 2-grace deleted) $(summary 2-grace reported) $(planned 2-grace)" "0 0 0 "
check "2. waiting: A v1, C v2 (marked, grace not over); B is in its 30 days, not waiting" "$(planned 2-grace waiting)" \
  "A v1 retention,C v2 retention"
check "2. B is protected: a takedown in its 30 days (no marked row)" "$(protected 2-grace)" "B takedown_retention_period 0"
check "2. A's rows: v1 pending, no attempt yet" "$(admin state A)" \
  "1=pending_deletion/0 2=active/0 3=active/0 4=active/0 5=active/0 6=active/0"
admin backdate 21 > "${OUT}/2-backdate.log"
rc="$(job_env 2-grace-long PACKAGE_RETENTION_PRESIGN_TTL_SECONDS=1800,PACKAGE_RETENTION_GRACE_MARGIN_SECONDS=300 run)"
check "2. marked 21 minutes ago, TTL 1800 + margin 300 from the environment: still waiting, nothing planned" \
  "${rc} $(field 2-grace-long start grace_seconds) $(planned 2-grace-long)/$(planned 2-grace-long waiting)" \
  "0 2100 /A v1 retention,C v2 retention"
rc1="$(job_env 2-bad-margin PACKAGE_RETENTION_GRACE_MARGIN_SECONDS=0 run --apply)"
rc2="$(job_env 2-bad-ttl PACKAGE_RETENTION_PRESIGN_TTL_SECONDS=-900 run --apply)"
rc3="$(job_env 2-bad-floor PACKAGE_RETENTION_PRESIGN_TTL_SECONDS=600,PACKAGE_RETENTION_GRACE_MARGIN_SECONDS=200 run --apply)"
check "2. margin 0, a negative TTL, a sum under 15 minutes: exit 1, config_error and summary only, nothing deleted" \
  "${rc1} ${rc2} ${rc3} $(whats 2-bad-margin) $(whats 2-bad-ttl) $(whats 2-bad-floor) $(summary 2-bad-floor nothing_deleted)" \
  "1 1 1 config_error,summary config_error,summary config_error,summary true"
rc="$(job 2-dry run)"
snap 2b
check "2. grace over, dry run: exit 0, plans A v1 and C v2 (C v1 is in use)" "${rc} $(planned 2-dry)" \
  "0 A v1 retention,C v2 retention"
check "2. the dry run changed no bucket and reported nothing" "$(same 2a 2b) $(admin reports)" "same deleted=0 failed=0"
rc="$(job 2-apply run --apply)"
check "2. --apply: exit 0, 4 objects deleted, 4 attempts reported, none skipped on the re-check" \
  "${rc} $(summary 2-apply deleted) $(summary 2-apply reported) $(summary 2-apply skipped_on_recheck)" "0 4 4 0"
check "2. --apply deleted what the dry run planned" "$(planned 2-apply)" "A v1 retention,C v2 retention"
check "2. each report: deleted" "$(planned 2-apply reported)" "A v1 deleted,C v2 deleted"
check "2. version 6 removed version 1: A has 2-6" "$(versions A)" "2 3 4 5 6"
check "2. C kept version 1 (in use) and 3-7" "$(versions C)" "1 3 4 5 6 7"
check "2. A's v1 rows are deleted, 1 attempt; Backend has 4 reports" "$(admin state A | cut -d' ' -f1) $(admin reports)" \
  "1=deleted/1 deleted=4 failed=0"
check "2. B in its 30 days: every version kept, every row active" "$(versions B) $(admin state B)" \
  "1 2 3 1=active/0 2=active/0 3=active/0"
admin backdate_takedown B 31 > "${OUT}/2-takedown-backdate.log"
rc="$(backend_mark 2-takedown)"
check "2. B taken down 31 days ago: Backend's worker marks every version, in use too (6 rows)" \
  "${rc} $(marked_count 2-takedown) $(planned mark-2-takedown marked)" "0 6 B v1,B v2,B v3"
admin backdate 21 >> "${OUT}/2-takedown-backdate.log"
rc="$(job 2-takedown run --apply)"
snap 2c
check "2. B past its 30 days, marked by Backend, --apply: exit 0, 6 deleted and reported" \
  "${rc} $(summary 2-takedown deleted) $(summary 2-takedown reported) $(planned 2-takedown)" \
  "0 6 6 B v1 takedown,B v2 takedown,B v3 takedown"
check "2. the takedown removed every version of B, in use too; its rows are deleted" "$(versions B) $(admin state B)" \
  "- 1=deleted/1 2=deleted/1 3=deleted/1"
check "2. the ledger is untouched (keys, ETags, times, bodies)" "$(same 2a 2c skillforge-ledger/)" "same"
check "2. the ledger still holds its 1 event" "$(count_in 2c skillforge-ledger/)" "1"
check "2. the raw bucket is untouched" "$(same 2a 2c skillforge-raw/)" "same"
check "2. a key that is not a final package key is untouched" \
  "$(admin keys skillforge-packages 00000000-0000-0000-0000-000000000007/ | wc -l | tr -d ' ')" "1"

# ------------------------------------------------------------------ 3. held marks, missing metadata, a lost report
admin seed3 > "${OUT}/seed3.log"
admin seed4 > "${OUT}/seed4.log"
rc="$(backend_mark 3)"
check "3. Backend's worker skips D v3 (NULL metadata) and goes on: marks A v2 and D v1 (4 rows)" \
  "${rc} $(marked_count 3) $(planned mark-3 marked) $(grep -q "Skipping unverified retention metadata: skill_id=$(skill D) version=3" "${OUT}/mark-3.stderr" && echo logged)" \
  "0 4 A v2,D v1 logged"
# A mark Backend's code would not make: a version in use (C v1).
admin mark C 1 > "${OUT}/3-mark.log"
admin backdate 21 >> "${OUT}/3-mark.log"
# A run that deleted A v2's claude_code object and then crashed before reporting it.
admin remove "$(skill A)/2/claude_code/package.zip"
snap 3a
rc="$(job 3-apply run --apply)"
snap 3b
check "3. --apply with held skills: exit 3" "${rc}" "3"
check "3. held: C v1 marked but the rule keeps it, D v3's metadata (that version only), E's lost takedown" \
  "$(held 3-apply)" "C marked_but_rule_keeps,D retention_metadata_incomplete,E takedown_not_in_database"
check "3. C v1 is untouched, objects and rows (no attempt)" "$(versions C) / $(admin state C | cut -d' ' -f1)" \
  "1 3 4 5 6 7 / 1=pending_deletion/0"
check "3. D v1 (marked by Backend) deleted and reported, D v3 (NULL metadata) kept: never marked, never deleted" \
  "$(versions D) / $(admin state D | cut -d' ' -f1) $(admin state D | cut -d' ' -f3)" \
  "2 3 4 5 6 7 / 1=deleted/1 3=active/0"
check "3. A v2 codex and D v1 deleted; A v2 claude_code, already gone, reported deleted (3 deleted, 4 reported, 1 absent)" \
  "$(summary 3-apply deleted) $(summary 3-apply reported) $(summary 3-apply absent) $(admin state A | cut -d' ' -f2)" \
  "3 4 1 2=deleted/1"
check "3. the absent one is A v2 claude_code" \
  "$(grep '"report_absent"' "${OUT}/3-apply.jsonl" | grep -c "$(skill A)/2/claude_code/")" "1"
check "3. E's takedown (ledger only, today) is in its 30 days: E keeps its versions" \
  "$(versions E) $(protected 3-apply | tr ',' '\n' | grep -c '^E takedown_retention_period')" "1 2 1"
check "3. the ledger is untouched (2 events)" "$(same 3a 3b skillforge-ledger/) $(count_in 3b skillforge-ledger/)" "same 2"

# ------------------------------------------------------------------ 4. the cap, and the schedules
admin seed5 > "${OUT}/seed5.log"
# Marking off (the default): neither the mark step nor the marking schedule runs Backend's worker; A v3 is due
# for it, and stays active.
pending_before="$(pending_rows)"
rc=0
compose --profile package-retention run --rm --no-deps -T package-retention-mark-schedule mark \
  > "${OUT}/mark-4-disabled.jsonl" 2> "${OUT}/mark-4-disabled.stderr" || rc=$?
# Backend's worker writes its warnings to stderr; compose writes only its own "Container ..." lines there.
check "4. the mark step, neither switch set: exit 0, one marking_disabled line (ours named), no output from Backend's worker" \
  "${rc} $(whats mark-4-disabled) $(field mark-4-disabled marking_disabled switch) $(
    { grep -v '^ Container ' "${OUT}/mark-4-disabled.stderr" || true; } | wc -l | tr -d ' ')" '0 marking_disabled "PACKAGE_RETENTION_MARKING_APPLY" 0'
rc=0
compose --profile package-retention run --rm --no-deps -T package-retention-mark-schedule schedule --step mark --once \
  > "${OUT}/4-mark-schedule-default.jsonl" 2> "${OUT}/4-mark-schedule-default.stderr" || rc=$?
check "4. the marking schedule by default: runs the step as mark-disabled, one marking_disabled line, exit 0" \
  "${rc} $(field 4-mark-schedule-default schedule_run mode) $(grep -c '"marking_disabled"' "${OUT}/4-mark-schedule-default.jsonl") $(
    field 4-mark-schedule-default schedule_done exit_code)" '0 "mark-disabled" 1 0'
rc1=0
rc2=0
compose --profile package-retention run --rm --no-deps -T -e PACKAGE_RETENTION_MARKING_APPLY=yes \
  package-retention-mark-schedule schedule --step mark --once > "${OUT}/4-mark-schedule-yes.log" 2>&1 || rc1=$?
compose run --rm --no-deps -T -e PACKAGE_RETENTION_MARKING_APPLY=yes package-retention-schedule schedule --once \
  > "${OUT}/4-schedule-marking-yes.log" 2>&1 || rc2=$?
check "4. PACKAGE_RETENTION_MARKING_APPLY=yes: both schedules refuse to run" \
  "${rc1} ${rc2} $(cat "${OUT}/4-mark-schedule-yes.log" "${OUT}/4-schedule-marking-yes.log" | grep -c 'MARKING_APPLY must be exactly true or false.*nothing was run')" \
  "1 1 2"
# Each switch alone is not enough: the off one is named, Backend's worker is not run.
rc1=0
rc2=0
compose --profile package-retention run --rm --no-deps -T -e PACKAGE_RETENTION_MARKING_APPLY=true \
  package-retention-mark-schedule mark > "${OUT}/mark-4-ours-only.jsonl" 2> "${OUT}/mark-4-ours-only.stderr" || rc1=$?
compose --profile package-retention run --rm --no-deps -T -e RETENTION_MARKING_ENABLED=true \
  package-retention-mark-schedule mark > "${OUT}/mark-4-backends-only.jsonl" 2> "${OUT}/mark-4-backends-only.stderr" || rc2=$?
check "4. only ours on: Backend's switch named; only Backend's on: ours named; both exit 0, nothing else run" \
  "${rc1} $(whats mark-4-ours-only) $(field mark-4-ours-only marking_disabled switch) / ${rc2} $(whats mark-4-backends-only) $(
    field mark-4-backends-only marking_disabled switch)" \
  '0 marking_disabled "RETENTION_MARKING_ENABLED" / 0 marking_disabled "PACKAGE_RETENTION_MARKING_APPLY"'
# Backend's own switch by itself: its worker run directly (not through our step), RETENTION_MARKING_ENABLED unset.
rc=0
compose --profile package-retention run --rm --no-deps -T --entrypoint python package-retention-mark-schedule \
  -m backend.app.services.retention_worker > "${OUT}/4-backend-worker-off.log" 2>&1 || rc=$?
check "4. Backend's worker run directly with its switch unset: exit 0 (it marks nothing; checked below)" "${rc}" "0"
rc1=0
rc2=0
compose --profile package-retention run --rm --no-deps -T -e RETENTION_MARKING_ENABLED=yes \
  package-retention-mark-schedule schedule --step mark --once > "${OUT}/4-mark-schedule-backend-yes.log" 2>&1 || rc1=$?
compose run --rm --no-deps -T -e RETENTION_MARKING_ENABLED=True package-retention-schedule schedule --once \
  > "${OUT}/4-schedule-backend-True.log" 2>&1 || rc2=$?
check "4. RETENTION_MARKING_ENABLED=yes or True (Backend would read off / on): both schedules refuse to run" \
  "${rc1} ${rc2} $(cat "${OUT}/4-mark-schedule-backend-yes.log" "${OUT}/4-schedule-backend-True.log" | grep -c 'RETENTION_MARKING_ENABLED must be exactly true or false.*nothing was run')" \
  "1 1 2"
check "4. nothing marked while marking is off: A v3 (due for Backend) still active, no pending row added" \
  "$(admin state A | cut -d' ' -f3) $(pending_rows)" "3=active/0 ${pending_before}"
rc="$(backend_mark 4)"
check "4. both switches on: Backend's worker marks A v3" "${rc} $(planned mark-4 marked)" "0 A v3"
admin backdate 21 > "${OUT}/4-mark.log"
# A Backend without #146: the function is not there (hidden by a rename, its grant kept), and A v3 is due.
reports_before="$(admin reports)"
owner_sql "ALTER FUNCTION public.report_package_deletion(uuid, uuid, text) RENAME TO report_package_deletion_hidden" \
  > "${OUT}/4-hide.log" 2>&1
rc="$(job 4-no-function run --apply)"
check "4. without report_package_deletion: exit 0, a start line, then skipped" \
  "${rc} $(whats 4-no-function) $(field 4-no-function skipped detail)" \
  '0 start,skipped "report_package_deletion not installed, skipping"'
rc="$(backend_mark 4-no-function)"
check "4. without report_package_deletion, the mark step skips too: exit 0, no worker run" \
  "${rc} $(whats mark-4-no-function) $(field mark-4-no-function mark_skipped detail)" \
  '0 mark_start,mark_skipped "report_package_deletion not installed, skipping"'
grants > "${OUT}/grants-4a.txt"
rc="$(backend_grant 4-backend-grant-no-function)"
grants > "${OUT}/grants-4b.txt"
check "4. without report_package_deletion, the grant step skips too: exit 0, one skipped line, nothing changed" \
  "${rc} $(grep -c '^package-retention-backend-grant: skipped' "${OUT}/4-backend-grant-no-function.log") $(
    grep -c '^package-retention-backend-grant:' "${OUT}/4-backend-grant-no-function.log") $(cmp -s "${OUT}/grants-4a.txt" "${OUT}/grants-4b.txt" && echo same)" \
  "0 1 1 same"
check "4. ...and nothing deleted or reported: A v3 still there and pending" \
  "$(versions A) $(admin state A | cut -d' ' -f3) $(admin reports)" "3 4 5 6 7 8 3=pending_deletion/0 ${reports_before}"
owner_sql "ALTER FUNCTION public.report_package_deletion_hidden(uuid, uuid, text) RENAME TO report_package_deletion" \
  >> "${OUT}/4-hide.log" 2>&1
rc="$(job 4-cap run --apply --max-deletes 0)"
check "4. over --max-deletes: exit 1, nothing deleted or reported" \
  "${rc} $(summary 4-cap nothing_deleted) $(versions A) $(admin state A | cut -d' ' -f3)" \
  "1 true 3 4 5 6 7 8 3=pending_deletion/0"
rc=0
compose run --rm --no-deps -T -e PACKAGE_RETENTION_APPLY=yes package-retention-schedule schedule --once \
  > "${OUT}/4-schedule-yes.log" 2>&1 || rc=$?
check "4. schedule with PACKAGE_RETENTION_APPLY=yes refuses to run" \
  "${rc} $(grep -c 'must be exactly true or false' "${OUT}/4-schedule-yes.log")" "1 1"
rc=0
compose run --rm --no-deps -T -e PACKAGE_RETENTION_GRACE_MARGIN_SECONDS=0 package-retention-schedule schedule --once \
  > "${OUT}/4-schedule-margin0.log" 2>&1 || rc=$?
check "4. schedule with PACKAGE_RETENTION_GRACE_MARGIN_SECONDS=0 refuses to run" \
  "${rc} $(grep -c 'GRACE_MARGIN_SECONDS must be more than 0.*nothing was run' "${OUT}/4-schedule-margin0.log")" "1 1"
rc1=0
rc2=0
compose run --rm --no-deps -T -e PACKAGE_RETENTION_MARK_AT=04:50 -e PACKAGE_RETENTION_AT=05:00 \
  package-retention-schedule schedule --once > "${OUT}/4-schedule-gap.log" 2>&1 || rc1=$?
compose --profile package-retention run --rm --no-deps -T -e PACKAGE_RETENTION_MARK_AT=04:50 -e PACKAGE_RETENTION_AT=05:00 \
  package-retention-mark-schedule schedule --step mark --once > "${OUT}/4-mark-schedule-gap.log" 2>&1 || rc2=$?
check "4. marking 10 minutes before the deletion pass (under the 20-minute grace): both schedules refuse to run" \
  "${rc1} ${rc2} $(cat "${OUT}/4-schedule-gap.log" "${OUT}/4-mark-schedule-gap.log" | grep -c 'must be at least the grace.*nothing was run')" \
  "1 1 2"
rc=0
compose run --rm --no-deps -T package-retention-schedule schedule --once > "${OUT}/4-schedule-default.jsonl" 2>&1 || rc=$?
check "4. schedule by default: a dry run (exit 3 for C, D, E; A keeps 3-8)" \
  "${rc} $(summary 4-schedule-default mode) $(versions A)" '3 "dry-run" 3 4 5 6 7 8'
rc=0
compose run --rm --no-deps -T -e PACKAGE_RETENTION_APPLY=true package-retention-schedule schedule --once \
  > "${OUT}/4-schedule-true.jsonl" 2>&1 || rc=$?
check "4. schedule with PACKAGE_RETENTION_APPLY=true deletes and reports: A v3 goes" \
  "${rc} $(summary 4-schedule-true mode) $(versions A) $(admin state A | cut -d' ' -f3)" \
  '3 "apply" 4 5 6 7 8 3=deleted/1'
snap 4z
check "4. the ledger is untouched by every run (2 events)" "$(same 3a 4z skillforge-ledger/) $(count_in 4z skillforge-ledger/)" "same 2"
bash "${HERE}/package-retention.sh" up > "${OUT}/4-up.log" 2>&1 && rc=0 || rc=$?
check "4. package-retention.sh up: Backend's grant step ran (granted), both schedules are healthy" \
  "${rc} $(grep -c '^package-retention-backend-grant: granted' "${OUT}/4-up.log") $(
    grep -c 'package-retention-mark-schedule and package-retention-schedule are healthy' "${OUT}/4-up.log")" "0 1 1"

# ------------------------------------------------------------------ 5. the job's rights
rc=0
compose run --rm --no-deps -T --entrypoint /app/entrypoint.sh -v "${FIXTURE}" package-retention \
  python /fixture/stack_fixture.py rights "$(skill C)/1/claude_code/package.zip" "$(skill A)/4/codex/package.zip" \
  > "${OUT}/5-rights.jsonl" 2> "${OUT}/5-rights.stderr" || rc=$?
check "5. the job's key and role: every refusal, and what it needs still works" \
  "${rc} $(py -c 'import json, sys; s=[json.loads(l) for l in open(sys.argv[1]) if "summary" in l]; print(s[-1]["failed"] if s else "crashed", end="")' "${OUT}/5-rights.jsonl")" \
  "0 0"
grep -h '"ok": false' "${OUT}/5-rights.jsonl" >&2 || true
check "5. after up: the role still reads skills' id, taken_down_at and retention_hold only, and writes nothing" \
  "$(owner_value "${SQL_ROLE_SKILLS}") $(owner_value "${SQL_ROLE_WRITES}")" "id,retention_hold,taken_down_at 0"
snap 5z
check "5. the ledger is untouched after the rights checks" "$(same 3a 5z skillforge-ledger/)" "same"
check "5. the function counted the one failed attempt on C v1 claude_code" "$(admin state C | cut -d' ' -f1)" \
  "1=claude_code:pending_deletion/1,codex:pending_deletion/0"

# ------------------------------------------------------------------ 6. holds, the lock, end to end
# 6a. A hold set after marking (Backend's set_retention_hold).
admin seed6 > "${OUT}/seed6.log"
rc="$(backend_mark 6a)"
check "6a. Backend's worker marks F v1" "${rc} $(planned mark-6a marked)" "0 F v1"
backend_hold F true
check "6a. Backend's set_retention_hold holds F" "$(admin hold_state F)" "true"
admin backdate 21 > "${OUT}/6a-backdate.log"
reports_before="$(admin reports)"
rc="$(job 6a-held run --apply)"
check "6a. F held after its v1 was marked, --apply: nothing deleted or reported, F protected with 2 marked rows" \
  "${rc} $(summary 6a-held deleted) $(summary 6a-held reported) $(protected 6a-held | tr ',' '\n' | grep '^F ')" \
  "3 0 0 F retention_hold 2"
check "6a. F keeps every version; v1's rows still pending, no attempt; no new report" \
  "$(versions F) $(admin state F | cut -d' ' -f1) $(admin reports)" "1 2 3 4 5 6 1=pending_deletion/0 ${reports_before}"
admin seed6b > "${OUT}/seed6b.log"
rc="$(backend_mark 6a-held)"
check "6a. F v7 added while F is held: Backend's worker marks nothing more of F" "${rc} $(marked_count 6a-held)" "0 0"
backend_hold F false
rc="$(job 6a-cleared run --apply)"
check "6a. the hold cleared: F v1 deleted and reported (2), F v2 waits for Backend's mark" \
  "$(summary 6a-cleared deleted) $(summary 6a-cleared reported) $(versions F) $(planned 6a-cleared waiting)" \
  "2 2 2 3 4 5 6 7 F v2 retention"

# 6b. A hold set while the job waits for Backend's lock (after it planned).
admin seed7 > "${OUT}/seed7.log"
rc="$(backend_mark 6b)"
check "6b. Backend's worker marks F v2 and G v1" "${rc} $(planned mark-6b marked)" "0 F v2,G v1"
admin backdate 21 > "${OUT}/6b-backdate.log"
reports_before="$(admin reports)"
lock_holder 6b-lock 1 hold G
rc="$(job 6b-hold-under-lock run --apply)"
lock_rc=0
wait "${LOCK_PID}" || lock_rc=$?
check "6b. the fixture held Backend's lock, saw the job wait, set G's hold and let go (exit 0)" \
  "${lock_rc} $(grep -c "set G's retention_hold under the lock" "${OUT}/6b-lock.log")" "0 1"
check "6b. the job planned F v2 and G v1, then deleted F v2 and skipped G v1 on the re-check (hold), reporting only F" \
  "$(planned 6b-hold-under-lock)/$(planned 6b-hold-under-lock skipped_on_recheck)/$(planned 6b-hold-under-lock reported)" \
  "F v2 retention,G v1 retention/G v1 retention_hold/F v2 deleted"
check "6b. G v1 is still there and pending, no attempt" "$(versions G) $(admin state G | cut -d' ' -f1)" \
  "1 2 3 4 5 6 1=pending_deletion/0"
backend_hold G false

# 6c. Two jobs racing on Backend's lock over the same two rows (G v1).
reports_before="$(admin reports | sed -E 's/deleted=([0-9]+).*/\1/')"
lock_holder 6c-lock 2
(job 6c-race-1 run --apply > "${OUT}/6c-race-1.rc") &
race1=$!
(job 6c-race-2 run --apply > "${OUT}/6c-race-2.rc") &
race2=$!
wait "${race1}" || true
wait "${race2}" || true
lock_rc=0
wait "${LOCK_PID}" || lock_rc=$?
check "6c. both jobs planned G v1 and waited for the lock together (the fixture saw 2 waiting)" \
  "${lock_rc} $(planned 6c-race-1) / $(planned 6c-race-2)" "0 G v1 retention / G v1 retention"
check "6c. each key deleted once and skipped once: deleted 2, skipped 2, reported 2, no problem, both exit 3 (C, D, E)" \
  "$(( $(summary 6c-race-1 deleted) + $(summary 6c-race-2 deleted) )) $((
    $(summary 6c-race-1 skipped_on_recheck) + $(summary 6c-race-2 skipped_on_recheck) )) $((
    $(summary 6c-race-1 reported) + $(summary 6c-race-2 reported) )) $(summary 6c-race-1 not_done)$(summary 6c-race-2 not_done) $(
    cat "${OUT}/6c-race-1.rc") $(cat "${OUT}/6c-race-2.rc")" \
  "2 2 2 nullnull 3 3"
check "6c. the loser of each key saw it deleted" \
  "$(cat "${OUT}/6c-race-1.jsonl" "${OUT}/6c-race-2.jsonl" | grep '"skipped_on_recheck"' | grep -c '"why": "now_deleted"')" "2"
check "6c. G v1's rows: deleted, one attempt each; Backend has exactly 2 new reports" \
  "$(admin state G | cut -d' ' -f1) $(( $(admin reports | sed -E 's/deleted=([0-9]+).*/\1/') - reports_before ))" \
  "1=deleted/1 2"

# 6d. End to end through both schedules: Backend's worker, then the deletion; a takedown with missing metadata.
admin seed8 > "${OUT}/seed8.log"
rc=0
compose --profile package-retention run --rm --no-deps -T -e PACKAGE_RETENTION_MARKING_APPLY=true \
  -e RETENTION_MARKING_ENABLED=true package-retention-mark-schedule schedule --step mark --once \
  > "${OUT}/6d-mark-schedule.jsonl" 2> "${OUT}/6d-mark-schedule.stderr" || rc=$?
check "6d. the marking schedule runs Backend's worker: H v1 marked, H v2 (in_use NULL) skipped" \
  "${rc} $(planned 6d-mark-schedule marked) $(field 6d-mark-schedule schedule_done exit_code) $(
    grep -q "Skipping unverified takedown retention metadata: skill_id=$(skill H) version=2" "${OUT}/6d-mark-schedule.stderr" \
      && echo logged)" \
  "0 H v1 0 logged"
admin backdate 21 > "${OUT}/6d-backdate.log"
rc=0
compose run --rm --no-deps -T -e PACKAGE_RETENTION_APPLY=true package-retention-schedule schedule --once \
  > "${OUT}/6d-schedule.jsonl" 2> "${OUT}/6d-schedule.stderr" || rc=$?
check "6d. then the deletion schedule deletes and reports H v1 (takedown); H v2 (in_use NULL) is held, not waiting" \
  "${rc} $(planned 6d-schedule) / $(planned 6d-schedule reported) / $(planned 6d-schedule waiting) / $(
    held 6d-schedule | tr ',' '\n' | grep '^H ')" \
  "3 H v1 takedown / H v1 deleted /  / H retention_metadata_incomplete"
check "6d. H keeps v2, its row active; v1's rows deleted" "$(versions H) $(admin state H)" "2 1=deleted/1 2=active/0"
snap 6z
check "6. the ledger is untouched by every run (the 3 events written by the fixture)" \
  "$(count_in 6z skillforge-ledger/) $(py -c 'import json, sys
a, b = (json.load(open(f, encoding="utf-8")) for f in sys.argv[1:3])
print("same" if all(b.get(k) == v for k, v in a.items() if k.startswith("skillforge-ledger/")) else "changed", end="")' \
  "${OUT}/snapshot-3a.json" "${OUT}/snapshot-6z.json")" "3 same"

note "${PASS} passed, ${FAIL} failed (${OUT}/results.txt)"
[ "${FAIL}" = 0 ]

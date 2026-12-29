#!/usr/bin/env bash
# The package retention job on a THROWAWAY stack: its own compose project, image tag, ports, secrets and volumes,
# removed at the end (KEEP=1 keeps them). Postgres with Backend's real schema (its migrations at a pinned commit) and
# Backend's own grant (its backend/scripts/retention_permissions.sql, run by package-retention-backend-grant), the
# SeaweedFS object store, the job's role and S3 identity, Backend's own mark_pending_deletion (its code, in the migrate
# image), then the job, dry run and --apply.
#
#   bash devops/package-retention/test-stack.sh            -> devops/package-retention/out/test/ (results.txt, *.jsonl)
#
# What it checks (each a PASS/FAIL line):
#   - without Backend's EXECUTE grant the job deletes nothing and exits 1; package-retention-backend-grant runs
#     Backend's SQL after db-init (exit 0, granted), again with the same result (idempotent); db-init keeps the grant;
#     without the function itself (a Backend before #146) the job skips (exit 0, a `start` and a `skipped` line,
#     nothing deleted) and so does the grant step (exit 0, `skipped`, nothing granted);
#   - without the ledger bucket (a branch without #120), the job deletes nothing and exits 1;
#   - 5 versions: Backend marks nothing, nothing to delete; a dry run never changes a bucket or a row;
#   - the grace is presigned-link TTL + margin (default 900 + 300 s), logged on the first line; a longer one from the
#     environment keeps a due row waiting; margin 0, a negative TTL or a sum under Backend's 15 minutes: exit 1,
#     nothing read or deleted, and the schedule refuses to start;
#   - version 6: Backend marks version 1, and the job waits out the 20 minutes; then it deletes version 1 (every
#     platform) and reports each attempt, and the rows are `deleted`; a version in use is kept; a takedown goes only
#     once its rows are marked;
#   - a marked version the rule keeps (in use; incomplete metadata) is held, not deleted, not reported; a marked row
#     whose object is already gone is reported deleted; the ledger is untouched by every run;
#   - deletion's two guards (Yousef's review of #162): --apply without PACKAGE_RETENTION_DELETE_APPROVED deletes nothing
#     and exits 1, saying why; the approval's run is looked up (github_stub.py, standing in for GitHub's API on the
#     stack's network): a failed run, another workflow, a head commit on neither DevOps nor main, a rate limit, an API
#     that can't be reached: --apply exits 1 and deletes nothing, a dry run warns and plans; package-retention-backend-settings reads Backend's DOWNLOAD_TTL_SECONDS (900) from
#     Backend's own code in Backend's image; a Backend TTL the grace doesn't cover by 300 s, or a TTL that can't be
#     read: --apply deletes nothing and exits 1, a dry run warns and plans;
#   - --max-deletes refuses the whole run; the schedule is a dry run unless PACKAGE_RETENTION_APPLY=true, refuses any
#     other value, and is healthy after `up`;
#   - the job's key and role are refused every write and every read they don't need, and Backend's function refuses
#     what it should (read-only transaction, an active package, a conflicting attempt_id) and is idempotent.
#
# Needs bash, Docker with compose v2, python3 (or python), git. On Windows, Git Bash.
#   PACKAGE_RETENTION_TEST_PROJECT   compose project (default skillforge-pkgret-test)
#   SKILLFORGE_IMAGE_TAG             image tag for the images it builds (default pkgret-test; never `local`)
#   BACKEND_REF                      Backend commit whose migrations, grant and marking code it uses (default: #146's
#                                    merge, 7a20852)
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
HERE=devops/package-retention
OUT="${HERE}/out/test"
PROJECT="${PACKAGE_RETENTION_TEST_PROJECT:-skillforge-pkgret-test}"
BACKEND_REF="${BACKEND_REF:-7a20852b52e29f43d3193e0dbe85592eff2a025d}"
export SKILLFORGE_IMAGE_TAG="${SKILLFORGE_IMAGE_TAG:-pkgret-test}"
[ "${SKILLFORGE_IMAGE_TAG}" != local ] || { echo "test-stack: SKILLFORGE_IMAGE_TAG=local would overwrite the shared images" >&2; exit 2; }
# .env.example's local values, never the user's .env; ports nothing else uses.
export COMPOSE_ENV_FILES=.env.example POSTGRES_PORT="${POSTGRES_PORT:-25439}" S3_PORT="${S3_PORT:-29019}"
export PACKAGE_RETENTION_SECRETS_DIR="./${OUT}/secrets"
export COMPOSE_PROJECT_NAME="${PROJECT}"
# Deletion's second key, as the team sets it after the shared integration tests pass: a run id. Here one github_stub.py
# answers for (passed, the retention workflow, head on DevOps); the job asks the stub, never GitHub. The checks that
# need it unset or another run say so.
export PACKAGE_RETENTION_DELETE_APPROVED=1000000001
STUB="${PROJECT}-github-stub"
STUB_API="http://${STUB}:8080"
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
    note "KEEP=1: the GitHub API stub ${STUB} left running too (docker rm -f ${STUB})"
    note "KEEP=1: project ${PROJECT} left running (docker compose -p ${PROJECT} down -v to remove it)"
  else
    docker rm -f "${STUB}" > /dev/null 2>&1 || true
    compose --profile '*' down -v --remove-orphans > "${OUT}/down.log" 2>&1 || true
  fi
}

# ------------------------------------------------------------------ helpers
FIXTURE="${ROOT}/${HERE}/stack_fixture.py:/fixture/stack_fixture.py:ro"
# The fixture as the database owner and the admin S3 key: seeding and looking.
admin() {
  compose run --rm --no-deps -T --entrypoint python -v "${FIXTURE}" \
    -e DATABASE_URL="postgresql://skillforge:${PG_PASSWORD}@postgres:5432/skillforge" \
    -e S3_ACCESS_KEY="${S3_ADMIN}" -e S3_SECRET_KEY="${S3_ADMIN_SECRET}" \
    package-retention /fixture/stack_fixture.py "$@"
}
# The job, as compose runs it (its own key and role), asking the GitHub API stub. Prints its exit code; output in
# OUT/<name>.jsonl.
job() {
  local name="$1" rc=0
  shift
  compose run --rm --no-deps -T -e PACKAGE_RETENTION_GITHUB_API="${STUB_API}" package-retention "$@" > "${OUT}/${name}.jsonl" 2> "${OUT}/${name}.stderr" || rc=$?
  echo "${rc}"
}
# The job with extra environment: job_env <name> <VAR=value[,VAR=value...]> <args...>. Prints its exit code.
job_env() {
  local name="$1" e rc=0
  local -a flags=(-e PACKAGE_RETENTION_GITHUB_API="${STUB_API}") vars=()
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
# Backend's TTL into the volume: the real probe (Backend's image), or `backend_settings <name> --fake '<json>'` to write
# that JSON instead, or `--remove`. Prints its exit code; output in OUT/<name>.log.
backend_settings() {
  local name="$1" rc=0
  case "${2:-}" in
    --fake) compose --profile package-retention run --rm --no-deps -T --entrypoint python package-retention-backend-settings \
              -c 'import sys; open("/backend-settings/backend-settings.json", "w").write(sys.argv[1])' "$3" ;;
    --remove) compose --profile package-retention run --rm --no-deps -T --entrypoint rm package-retention-backend-settings \
                -f /backend-settings/backend-settings.json ;;
    *) compose --profile package-retention run --rm --no-deps -T package-retention-backend-settings ;;
  esac > "${OUT}/${name}.log" 2>&1 || rc=$?
  echo "${rc}"
}
# Backend's grant step, as compose runs it after db-init. Prints its exit code; output in OUT/<name>.log.
backend_grant() {
  local rc=0
  compose --profile package-retention run --rm --no-deps -T package-retention-backend-grant > "${OUT}/$1.log" 2>&1 || rc=$?
  echo "${rc}"
}
# What Backend's SQL sets: the function's owner and ACL, and the table and column ACLs of the two tables it grants on.
grants() {
  owner_sql "SELECT 'function' AS what, proowner::regrole::text AS owner, proacl::text AS acl FROM pg_proc
             WHERE oid = to_regprocedure('public.report_package_deletion(uuid, uuid, text)')
             UNION ALL SELECT relname, relowner::regrole::text, relacl::text FROM pg_class
             WHERE relname IN ('packages', 'package_deletion_reports') AND relnamespace = 'public'::regnamespace
             UNION ALL SELECT c.relname || '.' || a.attname, '', a.attacl::text FROM pg_attribute a
             JOIN pg_class c ON c.oid = a.attrelid AND c.relnamespace = 'public'::regnamespace
             WHERE c.relname IN ('packages', 'package_deletion_reports') AND a.attacl IS NOT NULL ORDER BY 1"
}
skill() {
  local n
  case "$1" in A) n=1 ;; B) n=2 ;; C) n=3 ;; D) n=4 ;; E) n=5 ;; *) n=0 ;; esac
  printf '5c111000-0000-4000-8000-00000000000%s' "${n}"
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
# A field of the job's summary line, as JSON.
summary() { py -c 'import json, sys
lines = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.startswith("{")]
s = [l for l in lines if l.get("what") == "summary"]
v = s[-1] if s else {}
for part in sys.argv[2].split("."): v = v.get(part) if isinstance(v, dict) else None
print(json.dumps(v, sort_keys=True), end="")' "${OUT}/$1.jsonl" "$2"; }
# The keys of a run's lines of the given kinds (default: what it planned to delete), as "<skill letter> v<version>
# <reason>", sorted, unique, comma-separated. `planned NAME reported` gives "<letter> v<version> <result>" instead.
planned() { py -c 'import json, sys
ids = {"5c111000-0000-4000-8000-00000000000%d" % n: c for n, c in enumerate("ABCDE", 1)}
whats = sys.argv[2:] or ["delete", "would_delete"]
out = set()
for l in open(sys.argv[1], encoding="utf-8"):
    if not l.startswith("{"): continue
    e = json.loads(l)
    if e.get("what") in whats:
        s, v, p, _ = e["key"].split("/")
        out.add("%s v%s %s" % (ids.get(s, s), v, e.get("result") if e["what"] == "reported" else e.get("reason", "")))
print(",".join(sorted(out)), end="")' "${OUT}/$1.jsonl" "${@:2}"; }
# Backend's own mark_pending_deletion (Backend's code at BACKEND_REF, in the migrate image), committed. OUT/mark-<name>.log
# gets the number of keys it marked, then the keys; OUT/mark-<name>.stderr compose's lines and any error. Its exit code
# is the command's.
backend_mark() {
  compose --profile api run --rm --no-deps -T migrate python -c '
from backend.app.db.session import SessionLocal
from backend.app.services.retention_lifecycle import mark_pending_deletion
with SessionLocal() as db:
    marked = mark_pending_deletion(db)
    db.commit()
print(len(marked))
print("\n".join(marked))' > "${OUT}/mark-$1.log" 2> "${OUT}/mark-$1.stderr"
}
# One SQL statement as the database owner (the throwaway stack's postgres).
owner_sql() { compose exec -T postgres psql -U skillforge -d skillforge -v ON_ERROR_STOP=1 --no-psqlrc -q -c "$1"; }
marked_count() { head -n 1 "${OUT}/mark-$1.log" | tr -d '\r'; }
held() { py -c 'import json, sys
ids = {"5c111000-0000-4000-8000-00000000000%d" % n: c for n, c in enumerate("ABCDE", 1)}
print(",".join(sorted("%s %s" % (ids.get(e["skill_id"], e["skill_id"]), e["reason"]) for e in
      (json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.startswith("{")) if e.get("what") == "held")), end="")' \
  "${OUT}/$1.jsonl"; }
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

# ------------------------------------------------------------------ the stack
rm -rf "${OUT}"
mkdir -p "${OUT}"
trap cleanup EXIT
note "project ${PROJECT}, images :${SKILLFORGE_IMAGE_TAG}, Backend ${BACKEND_REF}"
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
# The GitHub API stub, on the stack's network, as the job's user, read-only, no secret. The cleanup removes it.
docker rm -f "${STUB}" > /dev/null 2>&1 || true
step github-stub docker run -d --name "${STUB}" --network "${PROJECT}_default" --user 10001:10001 --read-only   --cap-drop ALL --security-opt no-new-privileges:true -v "${ROOT}/${HERE}/github_stub.py:/stub/github_stub.py:ro"   --entrypoint python "skillforge-package-retention:${SKILLFORGE_IMAGE_TAG}" /stub/github_stub.py --port 8080
for _ in $(seq 1 40); do docker logs "${STUB}" 2>&1 | grep -q 'github-stub: ready' && break; sleep 0.25; done
docker logs "${STUB}" 2>&1 | grep -q 'github-stub: ready' || { echo "test-stack: the GitHub API stub did not start" >&2; exit 1; }
step objectstore-init compose --profile objectstore run --rm --no-deps -T objectstore-init
step migrate compose --profile api run --rm --no-deps -T migrate
rc=0
compose --profile package-retention run --rm --no-deps -T package-retention-db-init > "${OUT}/db-init.log" 2>&1 || rc=$?
compose --profile package-retention run --rm --no-deps -T package-retention-s3-init > "${OUT}/s3-init.log" 2>&1 || rc=$((rc + 10))
check "the role and the S3 identity are set up (db-init and s3-init exit 0)" "${rc}" "0"
[ "${rc}" = 0 ] || exit 1
check "db-init says Backend's grant is not there yet" "$(grep -c 'report_package_deletion: NOT GRANTED YET' "${OUT}/db-init.log")" "1"
rc="$(backend_settings backend-settings)"
check "package-retention-backend-settings reads Backend's DOWNLOAD_TTL_SECONDS from Backend's code (exit 0, 900)" \
  "${rc} $(grep -c '"download_ttl_seconds": 900' "${OUT}/backend-settings.log")" "0 1"

# ------------------------------------------------------------------ Backend's grant (its retention_permissions.sql)
rc="$(job 0-no-grant run --apply)"
check "0. without Backend's EXECUTE grant: exit 1, nothing deleted" \
  "${rc} $(summary 0-no-grant nothing_deleted) $(grep -c 'retention_permissions.sql' "${OUT}/0-no-grant.jsonl")" "1 true 1"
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

# ------------------------------------------------------------------ 0. no ledger bucket: nothing deleted
if admin keys skillforge-ledger > /dev/null 2>&1; then
  note "0. skipped: the ledger bucket exists already (objectstore-init makes it once #120 is merged)"
else
  rc="$(job 0-no-ledger run --apply)"
  check "0. no ledger bucket: exit 1, nothing deleted" "${rc} $(summary 0-no-ledger nothing_deleted)" "1 true"
fi

# ------------------------------------------------------------------ 1. five versions
admin seed1 > "${OUT}/seed1.log"
backend_mark 1 || true
check "1. five versions: Backend marks nothing" "$(marked_count 1)" "0"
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
backend_mark 2 || true
check "2. Backend marks A v1 and C v2 (4 rows)" "$(marked_count 2)" "4"
snap 2a
rc="$(job 2-grace run --apply)"
check "2. the first line is the effective grace: TTL 900 + margin 300 = 1200 s" \
  "$(whats 2-grace | cut -d, -f1) $(field 2-grace start grace_seconds grace presign_ttl_seconds grace_margin_seconds)" \
  'start 1200 "0:20:00" 900 300'
check "2. within the 20 minutes: exit 0, nothing deleted or reported" \
  "${rc} $(summary 2-grace deleted) $(summary 2-grace reported) $(planned 2-grace)" "0 0 0 "
check "2. waiting: A v1, C v2 (marked, grace not over), all of B (takedown, not marked)" "$(planned 2-grace waiting)" \
  "A v1 retention,B v1 takedown,B v2 takedown,B v3 takedown,C v2 retention"
check "2. A's rows: v1 pending, no attempt yet" "$(admin state A)" \
  "1=pending_deletion/0 2=active/0 3=active/0 4=active/0 5=active/0 6=active/0"
admin backdate 21 > "${OUT}/2-backdate.log"
rc="$(job_env 2-grace-long PACKAGE_RETENTION_PRESIGN_TTL_SECONDS=1800,PACKAGE_RETENTION_GRACE_MARGIN_SECONDS=300 run)"
check "2. marked 21 minutes ago, TTL 1800 + margin 300 from the environment: still waiting, nothing planned" \
  "${rc} $(field 2-grace-long start grace_seconds) $(planned 2-grace-long)/$(planned 2-grace-long waiting)" \
  "0 2100 /A v1 retention,B v1 takedown,B v2 takedown,B v3 takedown,C v2 retention"
rc1="$(job_env 2-bad-margin PACKAGE_RETENTION_GRACE_MARGIN_SECONDS=0 run --apply)"
rc2="$(job_env 2-bad-ttl PACKAGE_RETENTION_PRESIGN_TTL_SECONDS=-900 run --apply)"
rc3="$(job_env 2-bad-floor PACKAGE_RETENTION_PRESIGN_TTL_SECONDS=600,PACKAGE_RETENTION_GRACE_MARGIN_SECONDS=200 run --apply)"
check "2. margin 0, a negative TTL, a sum under 15 minutes: exit 1, config_error and summary only, nothing deleted" \
  "${rc1} ${rc2} ${rc3} $(whats 2-bad-margin) $(whats 2-bad-ttl) $(whats 2-bad-floor) $(summary 2-bad-floor nothing_deleted)" \
  "1 1 1 config_error,summary config_error,summary config_error,summary true"
# Deletion's guards, with A v1 and C v2 due. Each refusal: exit 1 before anything is read, nothing deleted or reported.
rc="$(job_env 2-not-approved PACKAGE_RETENTION_DELETE_APPROVED= run --apply)"
check "2. --apply without PACKAGE_RETENTION_DELETE_APPROVED: exit 1, delete_not_approved, nothing deleted" \
  "${rc} $(whats 2-not-approved) $(summary 2-not-approved nothing_deleted) $(versions A) $(admin reports)" \
  "1 start,delete_not_approved,summary true 1 2 3 4 5 6 deleted=0 failed=0"
rc="$(job_env 2-not-approved-yes PACKAGE_RETENTION_DELETE_APPROVED=yes run --apply)"
check "2. PACKAGE_RETENTION_DELETE_APPROVED=yes (not a run id): exit 1, config_error" \
  "${rc} $(whats 2-not-approved-yes)" "1 config_error,summary"
# The approval's run, looked up (the stub's runs: github_stub.py). Each refusal: exit 1 before anything is read.
rc1="$(job_env 2-run-failed PACKAGE_RETENTION_DELETE_APPROVED=1000000002 run --apply)"
rc2="$(job_env 2-run-other PACKAGE_RETENTION_DELETE_APPROVED=1000000003 run --apply)"
rc3="$(job_env 2-run-unmerged PACKAGE_RETENTION_DELETE_APPROVED=1000000004 run --apply)"
rc4="$(job_env 2-run-ratelimit PACKAGE_RETENTION_DELETE_APPROVED=1000000005 run --apply)"
rc5="$(job_env 2-run-missing PACKAGE_RETENTION_DELETE_APPROVED=999 run --apply)"
rc6="$(job_env 2-run-noapi "PACKAGE_RETENTION_GITHUB_API=http://${PROJECT}-no-such-host:8080" run --apply)"
check "2. approval run failed / another workflow / head on neither branch / rate limit / no such run / API unreachable: exit 1, delete_approval_unverified, nothing deleted"   "${rc1}${rc2}${rc3}${rc4}${rc5}${rc6} $(whats 2-run-failed) $(whats 2-run-noapi) $(versions A) $(admin reports)"   "111111 start,delete_approval_unverified,summary start,delete_approval_unverified,summary 1 2 3 4 5 6 deleted=0 failed=0"
check "2. ...each says why"   "$(for n in failed other unmerged ratelimit missing noapi; do grep -c -E 'did not pass|not the shared retention|on neither DevOps nor main|rate limit|there is no run|could not be reached' "${OUT}/2-run-${n}.jsonl"; done | tr '
' ' ')"   "1 1 1 1 1 1 "
rc="$(job_env 2-run-old PACKAGE_RETENTION_DELETE_APPROVED=1000000009 run --apply)"
check "2. a passed run created more than 7 days ago: exit 1, delete_approval_unverified, says why" \
  "${rc} $(whats 2-run-old) $(grep -c 'from the last 7 days' "${OUT}/2-run-old.jsonl")" \
  "1 start,delete_approval_unverified,summary 1"
rc="$(job_env 2-run-failed-dry PACKAGE_RETENTION_DELETE_APPROVED=1000000002 run)"
check "2. ...and a dry run with the failed run warns and still plans"   "${rc} $(field 2-run-failed-dry delete_approval_unverified warning) $(planned 2-run-failed-dry)"   "0 true A v1 retention,C v2 retention"
rc="$(job_env 2-run-main PACKAGE_RETENTION_DELETE_APPROVED=1000000007 run)"
check "2. a passed run whose head is on main is verified (on_branch main); 1000000001's on DevOps"   "${rc} $(py -c 'import json,sys; print(json.loads(open(sys.argv[1]).readline())["delete_approval_verified"]["on_branch"], end="")' "${OUT}/2-run-main.jsonl")"   "0 main"
rc0="$(backend_settings 2-ttl-1800 --fake '{"download_ttl_seconds": 1800}')"
rc1="$(job 2-ttl-short run --apply)"
rc2="$(job 2-ttl-short-dry run)"
check "2. Backend's TTL 1800: grace 1200 is under 1800 + 300, --apply exits 1 (grace_under_backend_ttl, needs 2100), nothing deleted" \
  "${rc0} ${rc1} $(whats 2-ttl-short) $(field 2-ttl-short grace_under_backend_ttl needed_seconds) $(versions A)" \
  "0 1 start,grace_under_backend_ttl,summary 2100 1 2 3 4 5 6"
check "2. ...and a dry run warns and still plans" \
  "${rc2} $(field 2-ttl-short-dry grace_under_backend_ttl warning) $(planned 2-ttl-short-dry)" \
  "0 true A v1 retention,C v2 retention"
rc="$(job_env 2-ttl-raised PACKAGE_RETENTION_PRESIGN_TTL_SECONDS=1800 run)"
check "2. ...with PACKAGE_RETENTION_PRESIGN_TTL_SECONDS raised to 1800, no warning" \
  "${rc} $(grep -c grace_under_backend_ttl "${OUT}/2-ttl-raised.jsonl")" "0 0"
rc0="$(backend_settings 2-ttl-remove --remove)"
rc1="$(job 2-ttl-missing run --apply)"
rc2="$(job 2-ttl-missing-dry run)"
check "2. Backend's TTL not read: --apply exits 1 (backend_ttl_unreadable), a dry run warns and plans" \
  "${rc0} ${rc1} $(whats 2-ttl-missing) ${rc2} $(field 2-ttl-missing-dry backend_ttl_unreadable warning) $(planned 2-ttl-missing-dry)" \
  "0 1 start,backend_ttl_unreadable,summary 0 true A v1 retention,C v2 retention"
rc0="$(backend_settings 2-ttl-error --fake '{"error": "Backend could not be imported"}')"
rc1="$(job 2-ttl-error run --apply)"
check "2. Backend's TTL recorded as unreadable when the stack came up: --apply exits 1" \
  "${rc0} ${rc1} $(whats 2-ttl-error)" "0 1 start,backend_ttl_unreadable,summary"
rc="$(backend_settings 2-ttl-again)"
check "2. the probe again: Backend's 900 back" "${rc} $(grep -c '"download_ttl_seconds": 900' "${OUT}/2-ttl-again.log")" "0 1"
check "2. none of the refused runs deleted or reported anything" "$(versions A) $(admin reports)" \
  "1 2 3 4 5 6 deleted=0 failed=0"
rc="$(job 2-dry run)"
snap 2b
check "2. grace over, dry run: exit 0, plans A v1 and C v2 (C v1 is in use)" "${rc} $(planned 2-dry)" \
  "0 A v1 retention,C v2 retention"
check "2. the dry run changed no bucket and reported nothing" "$(same 2a 2b) $(admin reports)" "same deleted=0 failed=0"
rc="$(job 2-apply run --apply)"
check "2. --apply: exit 0, 4 objects deleted, 4 attempts reported" \
  "${rc} $(summary 2-apply deleted) $(summary 2-apply reported)" "0 4 4"
check "2. --apply deleted what the dry run planned" "$(planned 2-apply)" "A v1 retention,C v2 retention"
check "2. each report: deleted" "$(planned 2-apply reported)" "A v1 deleted,C v2 deleted"
check "2. version 6 removed version 1: A has 2-6" "$(versions A)" "2 3 4 5 6"
check "2. C kept version 1 (in use) and 3-7" "$(versions C)" "1 3 4 5 6 7"
check "2. A's v1 rows are deleted, 1 attempt; Backend has 4 reports" "$(admin state A | cut -d' ' -f1) $(admin reports)" \
  "1=deleted/1 deleted=4 failed=0"
check "2. the takedown is not marked: B keeps every version" "$(versions B)" "1 2 3"
admin mark B 1 2 3 > "${OUT}/2-mark-b.log"
admin backdate 21 >> "${OUT}/2-mark-b.log"
rc="$(job 2-takedown run --apply)"
snap 2c
check "2. B marked (as Backend's code does not yet), --apply: exit 0, 6 deleted and reported" \
  "${rc} $(summary 2-takedown deleted) $(summary 2-takedown reported) $(planned 2-takedown)" \
  "0 6 6 B v1 takedown,B v2 takedown,B v3 takedown"
check "2. the takedown removed every version of B, in use too; its rows are deleted" "$(versions B) $(admin state B)" \
  "- 1=deleted/1 2=deleted/1 3=deleted/1"
check "2. the ledger is untouched (keys, ETags, times, bodies)" "$(same 2a 2c skillforge-ledger/)" "same"
check "2. the ledger still holds its 1 event" "$(count_in 2c skillforge-ledger/)" "1"
check "2. the raw bucket is untouched" "$(same 2a 2c skillforge-raw/)" "same"
check "2. a key that is not a final package key is untouched" \
  "$(admin keys skillforge-packages 00000000-0000-0000-0000-000000000007/ | wc -l | tr -d ' ')" "1"

# ------------------------------------------------------------------ 3. held marks, incomplete metadata, a lost report
admin seed3 > "${OUT}/seed3.log"
rc=0
backend_mark 3 || rc=$?
check "3. Backend's marking refuses while any version's metadata is NULL (D v3)" \
  "$([ "${rc}" != 0 ] && echo refused) $(grep -q 'ValueError: Unverified retention metadata' "${OUT}/mark-3.stderr" && echo unverified)" \
  "refused unverified"
# Marks Backend's code would not make: a version in use (C v1), a skill with incomplete metadata (D v1).
admin mark C 1 > "${OUT}/3-mark.log"
admin mark D 1 >> "${OUT}/3-mark.log"
# A run that deleted A v2's claude_code object and then crashed before reporting it.
admin seed4 > "${OUT}/seed4.log"
admin mark A 2 >> "${OUT}/3-mark.log"
admin backdate 21 >> "${OUT}/3-mark.log"
admin remove "$(skill A)/2/claude_code/package.zip"
snap 3a
rc="$(job 3-apply run --apply)"
snap 3b
check "3. --apply with held skills: exit 3" "${rc}" "3"
check "3. held: C and D marked but the rule keeps them, D's metadata, E's lost takedown" "$(held 3-apply)" \
  "C marked_but_rule_keeps,D marked_but_rule_keeps,D retention_metadata_incomplete,E takedown_not_in_database"
check "3. C v1 and D are untouched, objects and rows (no attempt)" \
  "$(versions C) / $(versions D) / $(admin state C | cut -d' ' -f1) $(admin state D | cut -d' ' -f1)" \
  "1 3 4 5 6 7 / 1 2 3 4 5 6 7 / 1=pending_deletion/0 1=pending_deletion/0"
check "3. A v2: codex deleted; claude_code, already gone, reported deleted (1 deleted, 2 reported, 1 absent)" \
  "$(summary 3-apply deleted) $(summary 3-apply reported) $(summary 3-apply absent) $(admin state A | cut -d' ' -f2)" \
  "1 2 1 2=deleted/1"
check "3. the absent one is A v2 claude_code" \
  "$(grep '"report_absent"' "${OUT}/3-apply.jsonl" | grep -c "$(skill A)/2/claude_code/")" "1"
check "3. E's takedown is not marked: E keeps its versions" "$(versions E)" "1 2"
check "3. the ledger is untouched (2 events)" "$(same 3a 3b skillforge-ledger/) $(count_in 3b skillforge-ledger/)" "same 2"

# ------------------------------------------------------------------ 4. the cap, and the schedule
admin seed5 > "${OUT}/seed5.log"
admin mark A 3 > "${OUT}/4-mark.log"
admin backdate 21 >> "${OUT}/4-mark.log"
# A Backend without #146: the function is not there (hidden by a rename, its grant kept), and A v3 is due.
reports_before="$(admin reports)"
owner_sql "ALTER FUNCTION public.report_package_deletion(uuid, uuid, text) RENAME TO report_package_deletion_hidden" \
  > "${OUT}/4-hide.log" 2>&1
rc="$(job 4-no-function run --apply)"
check "4. without report_package_deletion: exit 0, a start line, then skipped" \
  "${rc} $(whats 4-no-function) $(field 4-no-function skipped detail)" \
  '0 start,skipped "report_package_deletion not installed, skipping"'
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
compose run --rm --no-deps -T -e PACKAGE_RETENTION_GITHUB_API="${STUB_API}" -e PACKAGE_RETENTION_APPLY=yes package-retention-schedule schedule --once \
  > "${OUT}/4-schedule-yes.log" 2>&1 || rc=$?
check "4. schedule with PACKAGE_RETENTION_APPLY=yes refuses to run" \
  "${rc} $(grep -c 'must be exactly true or false' "${OUT}/4-schedule-yes.log")" "1 1"
rc=0
compose run --rm --no-deps -T -e PACKAGE_RETENTION_GITHUB_API="${STUB_API}" -e PACKAGE_RETENTION_GRACE_MARGIN_SECONDS=0 package-retention-schedule schedule --once \
  > "${OUT}/4-schedule-margin0.log" 2>&1 || rc=$?
check "4. schedule with PACKAGE_RETENTION_GRACE_MARGIN_SECONDS=0 refuses to run" \
  "${rc} $(grep -c 'GRACE_MARGIN_SECONDS must be more than 0.*nothing was run' "${OUT}/4-schedule-margin0.log")" "1 1"
rc=0
compose run --rm --no-deps -T -e PACKAGE_RETENTION_GITHUB_API="${STUB_API}" package-retention-schedule schedule --once > "${OUT}/4-schedule-default.jsonl" 2>&1 || rc=$?
check "4. schedule by default: a dry run (exit 3 for C, D, E; A keeps 3-8)" \
  "${rc} $(summary 4-schedule-default mode) $(versions A)" '3 "dry-run" 3 4 5 6 7 8'
rc=0
compose run --rm --no-deps -T -e PACKAGE_RETENTION_GITHUB_API="${STUB_API}" -e PACKAGE_RETENTION_APPLY=true -e PACKAGE_RETENTION_DELETE_APPROVED= \
  package-retention-schedule schedule --once > "${OUT}/4-schedule-not-approved.jsonl" 2>&1 || rc=$?
check "4. schedule with PACKAGE_RETENTION_APPLY=true alone: the run refuses (exit 1, delete_not_approved), A keeps 3-8" \
  "${rc} $(grep -c '"what": "delete_not_approved"' "${OUT}/4-schedule-not-approved.jsonl") $(versions A)" "1 1 3 4 5 6 7 8"
rc=0
compose run --rm --no-deps -T -e PACKAGE_RETENTION_GITHUB_API="${STUB_API}" -e PACKAGE_RETENTION_APPLY=true package-retention-schedule schedule --once \
  > "${OUT}/4-schedule-true.jsonl" 2>&1 || rc=$?
check "4. schedule with PACKAGE_RETENTION_APPLY=true deletes and reports: A v3 goes" \
  "${rc} $(summary 4-schedule-true mode) $(versions A) $(admin state A | cut -d' ' -f3)" \
  '3 "apply" 4 5 6 7 8 3=deleted/1'
snap 4z
check "4. the ledger is untouched by every run (2 events)" "$(same 3a 4z skillforge-ledger/) $(count_in 4z skillforge-ledger/)" "same 2"
bash "${HERE}/package-retention.sh" up > "${OUT}/4-up.log" 2>&1 && rc=0 || rc=$?
check "4. package-retention.sh up: Backend's grant step ran (granted), Backend's TTL read (900), the schedule is healthy" \
  "${rc} $(grep -c '^package-retention-backend-grant: granted' "${OUT}/4-up.log") $(grep -c '"download_ttl_seconds": 900' "${OUT}/4-up.log")" \
  "0 1 1"

# ------------------------------------------------------------------ 5. the job's rights
rc=0
compose run --rm --no-deps -T --entrypoint /app/entrypoint.sh -v "${FIXTURE}" package-retention \
  python /fixture/stack_fixture.py rights "$(skill C)/1/claude_code/package.zip" "$(skill A)/4/codex/package.zip" \
  > "${OUT}/5-rights.jsonl" 2> "${OUT}/5-rights.stderr" || rc=$?
check "5. the job's key and role: every refusal, and what it needs still works" \
  "${rc} $(py -c 'import json, sys; s=[json.loads(l) for l in open(sys.argv[1]) if "summary" in l]; print(s[-1]["failed"] if s else "crashed", end="")' "${OUT}/5-rights.jsonl")" \
  "0 0"
grep -h '"ok": false' "${OUT}/5-rights.jsonl" >&2 || true
snap 5z
check "5. the ledger is untouched after the rights checks" "$(same 3a 5z skillforge-ledger/)" "same"
check "5. the function counted the one failed attempt on C v1 claude_code" "$(admin state C | cut -d' ' -f1)" \
  "1=claude_code:pending_deletion/1,codex:pending_deletion/0"

note "${PASS} passed, ${FAIL} failed (${OUT}/results.txt)"
[ "${FAIL}" = 0 ]

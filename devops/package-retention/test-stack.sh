#!/usr/bin/env bash
# The package retention job on a THROWAWAY stack: its own compose project, image tag, ports, secrets and volumes,
# removed at the end (KEEP=1 keeps them). Postgres with Backend's real schema (its migrations at a pinned commit), the
# SeaweedFS object store, the job's role and S3 identity, then the job itself, dry run and --apply.
#
#   bash devops/package-retention/test-stack.sh            -> devops/package-retention/out/test/ (results.txt, *.jsonl)
#
# What it checks (each a PASS/FAIL line):
#   - without the ledger bucket (a branch without #120), the job deletes nothing and exits 1;
#   - 5 versions: nothing to delete; a dry run never changes a bucket;
#   - version 6 removes version 1 (every platform); a version in use is kept; a takedown removes every version;
#   - the ledger is untouched (keys, ETags, times and bodies) by every run, the role and identity included;
#   - a skill with incomplete metadata is held (exit 3), a takedown the database lost is still done and reported;
#   - --max-deletes refuses the whole run; the schedule is a dry run unless PACKAGE_RETENTION_APPLY=true, refuses any
#     other value, and is healthy after `up`;
#   - the job's key and role are refused every write and every read they don't need.
#
# Needs bash, Docker with compose v2, python3 (or python), git. On Windows, Git Bash.
#   PACKAGE_RETENTION_TEST_PROJECT   compose project (default skillforge-pkgret-test)
#   SKILLFORGE_IMAGE_TAG             image tag for the images it builds (default pkgret-test; never `local`)
#   BACKEND_REF                      Backend commit whose migrations make the schema (default: #123's merge, fb32ce4)
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
HERE=devops/package-retention
OUT="${HERE}/out/test"
PROJECT="${PACKAGE_RETENTION_TEST_PROJECT:-skillforge-pkgret-test}"
BACKEND_REF="${BACKEND_REF:-fb32ce40f3b9a81ba2da0c8c63e7a5a31fbd9a20}"
export SKILLFORGE_IMAGE_TAG="${SKILLFORGE_IMAGE_TAG:-pkgret-test}"
[ "${SKILLFORGE_IMAGE_TAG}" != local ] || { echo "test-stack: SKILLFORGE_IMAGE_TAG=local would overwrite the shared images" >&2; exit 2; }
# .env.example's local values, never the user's .env; ports nothing else uses.
export COMPOSE_ENV_FILES=.env.example POSTGRES_PORT="${POSTGRES_PORT:-25439}" S3_PORT="${S3_PORT:-29019}"
export PACKAGE_RETENTION_SECRETS_DIR="./${OUT}/secrets"
export COMPOSE_PROJECT_NAME="${PROJECT}"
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
# The keys a run planned ("delete" or "would_delete"), as "<skill letter> v<version> <reason>" lines, sorted, unique.
planned() { py -c 'import json, sys
ids = {"5c111000-0000-4000-8000-00000000000%d" % n: c for n, c in enumerate("ABCDE", 1)}
out = set()
for l in open(sys.argv[1], encoding="utf-8"):
    if not l.startswith("{"): continue
    e = json.loads(l)
    if e.get("what") in ("delete", "would_delete"):
        s, v, p, _ = e["key"].split("/")
        out.add("%s v%s %s" % (ids.get(s, s), v, e["reason"]))
print(",".join(sorted(out)), end="")' "${OUT}/$1.jsonl"; }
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
step objectstore-init compose --profile objectstore run --rm --no-deps -T objectstore-init
step migrate compose --profile api run --rm --no-deps -T migrate
rc=0
compose --profile package-retention run --rm --no-deps -T package-retention-db-init > "${OUT}/db-init.log" 2>&1 || rc=$?
compose --profile package-retention run --rm --no-deps -T package-retention-s3-init > "${OUT}/s3-init.log" 2>&1 || rc=$((rc + 10))
check "the role and the S3 identity are set up (db-init and s3-init exit 0)" "${rc}" "0"
[ "${rc}" = 0 ] || exit 1

# ------------------------------------------------------------------ 0. no ledger bucket: nothing deleted
if admin keys skillforge-ledger > /dev/null 2>&1; then
  note "0. skipped: the ledger bucket exists already (objectstore-init makes it once #120 is merged)"
else
  rc="$(job 0-no-ledger run --apply)"
  check "0. no ledger bucket: exit 1, nothing deleted" "${rc} $(summary 0-no-ledger nothing_deleted)" "1 true"
fi

# ------------------------------------------------------------------ 1. five versions
admin seed1 > "${OUT}/seed1.log"
snap 1a
rc="$(job 1-dry run)"
snap 1b
check "1. five versions, dry run: exit 0, nothing planned" "${rc} $(planned 1-dry)" "0 "
check "1. the dry run changed no bucket" "$(same 1a 1b)" "same"
rc="$(job 1-apply run --apply)"
check "1. five versions, --apply: exit 0, nothing deleted" "${rc} $(summary 1-apply deleted)" "0 0"
check "1. A keeps versions 1-5" "$(versions A)" "1 2 3 4 5"

# ------------------------------------------------------------------ 2. version 6, a version in use, a takedown
admin seed2 > "${OUT}/seed2.log"
snap 2a
rc="$(job 2-dry run)"
snap 2b
expected="A v1 retention,B v1 takedown,B v2 takedown,B v3 takedown,C v2 retention"
check "2. dry run: exit 0" "${rc}" "0"
check "2. the plan: A v1 (retention), all of B (takedown, v3 in use), C v2 (C v1 is in use)" "$(planned 2-dry)" "${expected}"
check "2. the dry run changed no bucket" "$(same 2a 2b)" "same"
rc="$(job 2-apply run --apply)"
snap 2c
check "2. --apply: exit 0, 10 objects deleted" "${rc} $(summary 2-apply deleted)" "0 10"
check "2. --apply deleted what the dry run planned" "$(planned 2-apply)" "${expected}"
check "2. version 6 removed version 1: A has 2-6" "$(versions A)" "2 3 4 5 6"
check "2. the takedown removed every version of B" "$(versions B)" "-"
check "2. C kept version 1 (in use) and 3-7" "$(versions C)" "1 3 4 5 6 7"
check "2. the ledger is untouched (keys, ETags, times, bodies)" "$(same 2a 2c skillforge-ledger/)" "same"
check "2. the ledger still holds its 1 event" "$(count_in 2c skillforge-ledger/)" "1"
check "2. the raw bucket is untouched" "$(same 2a 2c skillforge-raw/)" "same"
check "2. a key that is not a final package key is untouched" \
  "$(admin keys skillforge-packages 00000000-0000-0000-0000-000000000007/ | wc -l | tr -d ' ')" "1"

# ------------------------------------------------------------------ 3. held: incomplete metadata; a takedown the DB lost
admin seed3 > "${OUT}/seed3.log"
snap 3a
rc="$(job 3-apply run --apply)"
snap 3b
check "3. --apply with a held skill: exit 3" "${rc}" "3"
check "3. held: D (metadata incomplete), E (takedown not in the database)" "$(held 3-apply)" \
  "D retention_metadata_incomplete,E takedown_not_in_database"
check "3. D is untouched (7 versions)" "$(versions D)" "1 2 3 4 5 6 7"
check "3. E's takedown from the ledger was done" "$(versions E)" "-"
check "3. the ledger is untouched (2 events)" "$(same 3a 3b skillforge-ledger/) $(count_in 3b skillforge-ledger/)" "same 2"

# ------------------------------------------------------------------ 4. the cap, and the schedule
admin seed4 > "${OUT}/seed4.log"
rc="$(job 4-cap run --apply --max-deletes 0)"
check "4. over --max-deletes: exit 1, nothing deleted" "${rc} $(summary 4-cap nothing_deleted) $(versions A)" \
  "1 true 2 3 4 5 6 7"
rc=0
compose run --rm --no-deps -T -e PACKAGE_RETENTION_APPLY=yes package-retention-schedule schedule --once \
  > "${OUT}/4-schedule-yes.log" 2>&1 || rc=$?
check "4. schedule with PACKAGE_RETENTION_APPLY=yes refuses to run" \
  "${rc} $(grep -c 'must be exactly true or false' "${OUT}/4-schedule-yes.log")" "1 1"
rc=0
compose run --rm --no-deps -T package-retention-schedule schedule --once > "${OUT}/4-schedule-default.jsonl" 2>&1 || rc=$?
check "4. schedule by default: a dry run (exit 3 for D, A keeps 2-7)" \
  "${rc} $(summary 4-schedule-default mode) $(versions A)" '3 "dry-run" 2 3 4 5 6 7'
rc=0
compose run --rm --no-deps -T -e PACKAGE_RETENTION_APPLY=true package-retention-schedule schedule --once \
  > "${OUT}/4-schedule-true.jsonl" 2>&1 || rc=$?
check "4. schedule with PACKAGE_RETENTION_APPLY=true deletes: A v2 goes" \
  "${rc} $(summary 4-schedule-true mode) $(versions A)" '3 "apply" 3 4 5 6 7'
snap 4z
check "4. the ledger is untouched by every run (2 events)" "$(same 3a 4z skillforge-ledger/) $(count_in 4z skillforge-ledger/)" "same 2"
bash "${HERE}/package-retention.sh" up > "${OUT}/4-up.log" 2>&1 && rc=0 || rc=$?
check "4. package-retention.sh up: the schedule is healthy" "${rc}" "0"

# ------------------------------------------------------------------ 5. the job's rights
rc=0
compose run --rm --no-deps -T --entrypoint /app/entrypoint.sh -v "${FIXTURE}" package-retention \
  python /fixture/stack_fixture.py rights > "${OUT}/5-rights.jsonl" 2> "${OUT}/5-rights.stderr" || rc=$?
check "5. the job's key and role: every refusal, and what it needs still works" \
  "${rc} $(py -c 'import json, sys; s=[json.loads(l) for l in open(sys.argv[1]) if "summary" in l]; print(s[-1]["failed"] if s else "crashed", end="")' "${OUT}/5-rights.jsonl")" \
  "0 0"
grep -h '"ok": false' "${OUT}/5-rights.jsonl" >&2 || true
snap 5z
check "5. the ledger is untouched after the rights checks" "$(same 3a 5z skillforge-ledger/)" "same"

note "${PASS} passed, ${FAIL} failed (${OUT}/results.txt)"
[ "${FAIL}" = 0 ]

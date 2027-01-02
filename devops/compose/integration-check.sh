#!/usr/bin/env bash
# OPS-03's integration check: proves a RUNNING stack works end to end, in fake LLM mode only.
#
#   bash devops/compose/integration-check.sh          # the end-to-end checks (about a minute)
#   bash devops/compose/integration-check.sh --kill   # plus the two crash tests (about 7 minutes)
#
# Needs a stack with all four profiles (api, worker, web, objectstore) and PACKAGE_STORAGE_ENABLED=true:
# `bash devops/compose/integration-day.sh up` starts one, and its `check` runs this. CI (the compose
# workflow's `worker` job) runs it with --kill. What it proves, and a recorded run: devops/compose.md.
#
#   1. web -> /api rewrite -> api: without a login the API answers 401; a project created through the
#      web app's origin is the API's, and another account gets 404 for it (projects keep to their owner).
#   2. A design run goes through RQ (queue `skills`) and the worker, to a SkillSpec version.
#   3. A compile run goes through the compile worker (PostgreSQL queue) to completed.
#   4. Its package is in SeaweedFS, and an admin's presigned link (signed for S3_PUBLIC_ENDPOINT)
#      downloads it from this machine with the recorded sha256; a changed link is refused.
#   --kill
#   5. The RQ worker is killed (SIGKILL) mid-job: it restarts, and the abandoned design run is failed
#      (worker_failure) by RQ's sweep and Backend's failure callback. Design runs are not retried.
#   6. The compile worker is killed mid-job: it restarts, the job is recovered after its 300 s limit
#      (+30 s), retried, and completes on attempt 2.
#   "Mid-job" is made certain, not timed: the check holds a database lock the job needs next (the
#   project's row; the artifacts table), so the job waits inside its transaction; the worker is
#   killed while it waits, then the lock is let go.
#
# Settings (environment, all optional):
#   DC         the compose command (default: docker compose with the four profiles, from the repo root)
#   CHECK_S3_DIRECT=HOST:PORT   step 4 sends the link's requests to the object store at HOST:PORT
#              over plain HTTP, as GitHub's port forwarder hands them to a codespace: the link's own
#              host in Host, then in X-Forwarded-Host only (both must download), then neither (must
#              be refused). For CI and laptops, to test a codespace-style S3_PUBLIC_ENDPOINT without
#              a codespace.
# In a codespace (links signed for its forwarded port 9000, which is Private), step 4 sends the
# codespace's GITHUB_TOKEN as X-Github-Token, from a file, never on a command line.
# The web app's and the API's addresses are read from the running stack (docker compose port).
# Login: a Backend with login (the Backend branch head) keeps projects to their owner, so every API
# call carries a token. The check signs in through devops/demo/seed.py's demo-account flow (mode
# token: login, or register the first time) as its own account, integration-check-...@example.com,
# with a random password that is never stored or printed. Step 1 needs a Backend with login (the
# release pin ff14b2e has it): one without it fails there.
# What it leaves behind: at the end it deletes that account through DELETE /auth/me (Backend #223),
# which takes its projects, runs and package with it. A Backend from before #223 (the release pin
# ff14b2e) has no such route: there the account and what it owns stay (projects keep their owner: ON
# DELETE RESTRICT), with no privileges, and a cleanup line says so. The second account step 1 makes,
# and the admin user step 4 makes for the download link, own nothing and are deleted at the end. It
# never prints a secret; tokens and the delete's password travel in mode-600 files, not argv.
# It refuses to run unless the worker logs LLM mode FAKE: no model is ever called.
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
cd "${ROOT}"
DC="${DC:-docker compose --profile api --profile worker --profile web --profile objectstore}"
KILL=0
case "${1:-}" in
  --kill) KILL=1 ;;
  "") ;;
  -h | --help) sed -n '2,46p' "$0"; exit 0 ;;
  *) echo "usage: $0 [--kill]" >&2; exit 2 ;;
esac

WORK=.demo/check            # gitignored (.demo/); relative, so Windows' Python can read it too
mkdir -p "${WORK}"
PY=""
for candidate in python3 python; do
  if "${candidate}" -c 'import sys' > /dev/null 2>&1; then PY="${candidate}"; break; fi
done

step() { printf '\n== %s\n' "$*"; }
pass() { printf 'PASS: %s\n' "$*"; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
[ -n "${PY}" ] || fail "needs python3 (or python) on this machine, to read JSON"

# MSYS_NO_PATHCONV: Git Bash on Windows must not rewrite the /paths passed into containers. Only
# here: curl on the host needs its /dev/null rewritten, so a value exported by the caller is dropped
# (with it set, curl fails with "(23) client returned ERROR on write").
unset MSYS_NO_PATHCONV
dc() { MSYS_NO_PATHCONV=1 ${DC} "$@"; }
# Every `exec` reads /dev/null: `docker compose exec -T` forwards stdin, and would swallow a pipe's.
sql() { dc exec -T postgres psql -U skillforge -d skillforge -v ON_ERROR_STOP=1 -Atc "$1" < /dev/null | tr -d '\r'; }
# field KEY...: one value from the JSON on stdin ("" for null)
field() { "${PY}" -c 'import json, sys
v = json.load(sys.stdin)
for k in sys.argv[1:]:
    v = v[k]
print("" if v is None else v)' "$@"; }
# The check account's "Authorization: Bearer ..." header, from a file (empty until it signs in).
AUTH_HEADERS="${WORK}/auth-headers"
: > "${AUTH_HEADERS}"
chmod 600 "${AUTH_HEADERS}"
post() { curl -fsS --max-time 20 -X POST -H "@${AUTH_HEADERS}" -H 'Content-Type: application/json' --data "$2" "${WEB}$1"; }
get() { curl -fsS --max-time 20 -H "@${AUTH_HEADERS}" "${WEB}$1"; }
# design_body PROJECT: a design run's JSON body. The request is the one AI's FakePipeline answers
# with (it ignores its input and returns ai/examples/analyzed-request/ai-engineer.json): the Backend
# head checks that the analysis echoes the request ("Analysis request mismatch", 503 otherwise),
# the release pin does not. Read from the file, so it follows AI's example.
design_body() {
  "${PY}" -c 'import json, sys
example = json.load(open("ai/examples/analyzed-request/ai-engineer.json", encoding="utf-8"))
print(json.dumps({"project_id": sys.argv[1], "request": example["request"], "targets": ["claude"]}))' "$1"
}
# api_token EMAIL PASSWORD: the account's access token, from seed.py's demo-account flow in the api
# container (registers the account the first time). The password reaches it through the
# environment (-e NAME), never a command line.
api_token() {
  (
    export SEED_DEMO_EMAIL="$1" SEED_DEMO_PASSWORD="$2"
    dc exec -T -e SEED_DEMO_EMAIL -e SEED_DEMO_PASSWORD api python - token < devops/demo/seed.py | tr -d '\r'
  )
}

# wait_for SECONDS WHAT COMMAND...: runs COMMAND every 3 s until it succeeds
wait_for() {
  local seconds="$1" what="$2" end
  shift 2
  end=$((SECONDS + seconds))
  until "$@" > /dev/null 2>&1; do
    [ "${SECONDS}" -lt "${end}" ] || fail "${what}: not within ${seconds} s"
    sleep 3
  done
}
design_status() { get "/api/v1/design-runs/$1" | field status; }
design_is() { [ "$(design_status "$1")" = "$2" ]; }
compile_is() { [ "$(get "/api/v1/runs/$1" | field status)" = "$2" ]; }
healthy() { [ "$(dc ps "$1" --format '{{.Health}}' 2> /dev/null | tr -d '\r')" = healthy ]; }
sql_true() { [ "$(sql "$1")" = t ]; }
blocked_on_lock() { sql_true "SELECT count(*) > 0 FROM pg_stat_activity WHERE datname = 'skillforge' AND wait_event_type = 'Lock'"; }

# hold_lock 'SQL': runs SQL (which takes a lock) in a background session's transaction, and keeps
# that transaction open until release_lock. Waits until the lock is held.
LOCK_HELD=0
LOCK_PID=""
LOCK_MARK="integration-check lock"
hold_lock() {
  dc exec -T postgres psql -U skillforge -d skillforge -v ON_ERROR_STOP=1 \
    -c "/* ${LOCK_MARK} */ BEGIN; $1; SELECT pg_sleep(900); COMMIT;" < /dev/null > /dev/null 2>&1 &
  LOCK_PID=$!
  LOCK_HELD=1
  wait_for 30 "the lock (${1})" sql_true \
    "SELECT count(*) > 0 FROM pg_stat_activity WHERE query LIKE '/* ${LOCK_MARK} */%' AND wait_event = 'PgSleep'"
}
release_lock() {
  [ "${LOCK_HELD}" = 1 ] || return 0
  sql "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE query LIKE '/* ${LOCK_MARK} */%' AND pid <> pg_backend_pid()" > /dev/null || true
  wait "${LOCK_PID}" 2> /dev/null || true
  LOCK_HELD=0
}

# crash SERVICE PATTERN: SIGKILLs the service's processes whose command line has PATTERN, as a
# crash would (not `docker stop`, which lets a worker finish its job). The container's main process
# dies with them, so Docker's restart policy brings the service back.
crash() {
  dc exec -T "$1" python -c 'import os, sys
pattern, me = sys.argv[1].encode(), os.getpid()
for pid in [p for p in os.listdir("/proc") if p.isdigit() and int(p) not in (1, me)]:
    try:
        command = open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ")
    except OSError:
        continue
    if pattern in command:
        print("killed", pid, command.decode().strip()[:90], flush=True)
        os.kill(int(pid), 9)' "$2" < /dev/null || true
}

ADMIN_EMAIL=""
OTHER_EMAIL=""
CHECK_EMAIL=""
CHECK_PASSWORD=""
OTHER_HEADERS="${WORK}/other-headers"
ADMIN_HEADERS="${WORK}/admin-headers"
DELETE_BODY="${WORK}/delete-body.json"
# delete_check_account: the check account goes through DELETE /auth/me (Backend #223), which deletes its
# projects, runs and packages in Backend's own order; a plain DELETE FROM users can't (the keys are RESTRICT).
# The password travels in a mode-600 body file and the token in the header file, never on a command line.
# A Backend from before #223 answers 405: the account is left, and the line says so.
delete_check_account() {
  local code
  [ -n "${CHECK_EMAIL}" ] && [ -s "${AUTH_HEADERS}" ] || return 0
  : > "${DELETE_BODY}"
  chmod 600 "${DELETE_BODY}"
  printf '{"password": "%s"}' "${CHECK_PASSWORD}" > "${DELETE_BODY}"
  code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 20 -X DELETE -H "@${AUTH_HEADERS}" \
    -H 'Content-Type: application/json' --data "@${DELETE_BODY}" "${API}/api/v1/auth/me" 2> /dev/null)" || true
  rm -f "${DELETE_BODY}"
  case "${code}" in
    204) echo "cleanup: deleted the check account ${CHECK_EMAIL} (DELETE /auth/me)" ;;
    405) echo "cleanup: left ${CHECK_EMAIL}: this Backend has no DELETE /auth/me (before Backend #223)" ;;
    *) echo "cleanup: left ${CHECK_EMAIL}: DELETE /auth/me answered ${code:-nothing}" >&2 ;;
  esac
}
cleanup() {
  # a codespace token, the second account's token, the admin's token
  rm -f "${WORK}/s3-headers" "${OTHER_HEADERS}" "${ADMIN_HEADERS}"
  if [ -n "${OTHER_EMAIL}" ]; then
    sql "DELETE FROM users WHERE email = '${OTHER_EMAIL}'" > /dev/null 2>&1 || true
  fi
  release_lock
  if [ -n "${ADMIN_EMAIL}" ]; then
    sql "DELETE FROM users WHERE email = '${ADMIN_EMAIL}'" > /dev/null 2>&1 || true
  fi
  # After release_lock: a project row the check still held would make the delete wait, then answer 409.
  delete_check_account
  rm -f "${AUTH_HEADERS}" "${DELETE_BODY}"
}
trap cleanup EXIT

# The published addresses (127.0.0.1:<port> from .env), as the browser and this machine reach them.
published() { dc port "$1" "$2" 2> /dev/null | head -n 1 | tr -d '\r'; }
WEB="http://$(published web 3000)"
API="http://$(published api 8000)"
if [ "${WEB}" = "http://" ] || [ "${API}" = "http://" ]; then
  fail "web or api publishes no port: is the stack up?"
fi

# ---------------------------------------------------------------- 0. the stack
step "0. the stack is up, in fake LLM mode, with package storage on"
dc ps --all --format '{{.Service}} {{.State}} {{.Health}} {{.ExitCode}}' | tr -d '\r' | sort
for service in api worker compile-worker web objectstore; do
  healthy "${service}" || fail "${service} is not healthy (docker compose logs ${service})"
done
# Logs are read into a variable first and never piped into `grep -q`: grep -q stops at the first
# match, docker compose logs then dies of SIGPIPE, and pipefail turns that into a failed check even
# though the line is there (a flake, seen 15 Dec 2026). The same for the worker-log check in step 2.
worker_log="$(dc logs --no-log-prefix worker 2> /dev/null)" || fail "could not read the worker's log"
grep -qF 'worker: LLM mode FAKE' <<< "${worker_log}" \
  || fail "the worker is not in fake LLM mode: this check never calls a model"
[ "$(dc exec -T compile-worker printenv PACKAGE_STORAGE_ENABLED < /dev/null | tr -d '\r')" = true ] \
  || fail "PACKAGE_STORAGE_ENABLED is not true in compile-worker"
S3_PUBLIC="$(dc exec -T api printenv S3_PUBLIC_ENDPOINT < /dev/null | tr -d '\r')"
pass "api, worker, compile-worker, web and objectstore healthy; LLM mode FAKE; storage on; links signed for ${S3_PUBLIC}"

# The check's own account (see the top): every call below carries its token.
# Its password stays in this shell (cleanup deletes the account with it); it is never printed.
CHECK_EMAIL="integration-check-$(date +%s)-$$-user@example.com"
CHECK_PASSWORD="check-user-$(date +%s)-$$-$RANDOM$RANDOM"
token="$(api_token "${CHECK_EMAIL}" "${CHECK_PASSWORD}")"
[ -n "${token}" ] || fail "could not sign in as ${CHECK_EMAIL} (devops/demo/seed.py token)"
printf 'Authorization: Bearer %s\n' "${token}" > "${AUTH_HEADERS}"
unset token
echo "signed in as ${CHECK_EMAIL}"

# ---------------------------------------------------------------- 1. web -> /api -> api
step "1. the browser's path: web (${WEB}) -> /api rewrite -> api, with a login"
code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 20 "${WEB}/api/v1/projects")"
[ "${code}" = 401 ] || fail "/api/v1/projects through web without a login answered ${code}, not 401"
echo "no login: 401"
headers="$(curl -fsS --max-time 20 -H "@${AUTH_HEADERS}" -D - -o "${WORK}/projects.json" "${WEB}/api/v1/projects" | tr -d '\r')"
printf '%s\n' "${headers}" | grep -iE '^(HTTP/|content-type:|content-security-policy:)' | cut -c1-110
printf '%s\n' "${headers}" | grep -qi '^content-type: application/json' || fail "/api/v1/projects through web is not JSON"
PROJECT="$(post /api/v1/projects "{\"name\": \"integration check $(date +%s)\", \"description\": \"devops/compose/integration-check.sh\"}" | field id)"
[ "$(curl -fsS --max-time 10 -H "@${AUTH_HEADERS}" "${API}/api/v1/projects/${PROJECT}" | field id)" = "${PROJECT}" ] \
  || fail "the project created through web is not in the API"
# Another account must not see it: Backend answers 404, not 403, so a project's existence doesn't leak.
OTHER_EMAIL="integration-check-$(date +%s)-$$-other@example.com"
token="$(api_token "${OTHER_EMAIL}" "check-other-$(date +%s)-$$-$RANDOM$RANDOM")"
[ -n "${token}" ] || fail "could not sign in as ${OTHER_EMAIL} (devops/demo/seed.py token)"
: > "${OTHER_HEADERS}"
chmod 600 "${OTHER_HEADERS}"
printf 'Authorization: Bearer %s\n' "${token}" > "${OTHER_HEADERS}"
unset token
code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 -H "@${OTHER_HEADERS}" "${API}/api/v1/projects/${PROJECT}")"
rm -f "${OTHER_HEADERS}"
[ "${code}" = 404 ] || fail "another account's request for project ${PROJECT} answered ${code}, not 404"
sql "DELETE FROM users WHERE email = '${OTHER_EMAIL}'" > /dev/null
OTHER_EMAIL=""
pass "no login: 401; project ${PROJECT} created through ${WEB}/api, read back from the API at ${API}; another account: 404"

# ---------------------------------------------------------------- 2. design run (RQ)
step "2. a design run through RQ (queue skills) and the worker"
DESIGN="$(post /api/v1/design-runs "$(design_body "${PROJECT}")" | field id)"
echo "design run ${DESIGN}: queued"
wait_for 120 "design run ${DESIGN} completed" design_is "${DESIGN}" completed
get "/api/v1/design-runs/${DESIGN}" > "${WORK}/design.json"
SPEC="$(field spec_version_id < "${WORK}/design.json")"
[ -n "${SPEC}" ] || fail "the completed design run has no spec version"
worker_log="$(dc logs --no-log-prefix worker | tr -d '\r')" || fail "could not read the worker's log"
grep -F "('${DESIGN}')" <<< "${worker_log}" | cut -c1-160 || true
grep -qF "Successfully completed backend.app.services.design_runs.execute_start_job('${DESIGN}')" <<< "${worker_log}" \
  || fail "the worker's log does not show the job"
pass "design run ${DESIGN} completed by the RQ worker: spec version ${SPEC} (v$(field version_number < "${WORK}/design.json"))"

# ---------------------------------------------------------------- 3. compile run
step "3. a compile run through the compile worker"
COMPILE="$(post /api/v1/runs "{\"project_id\": \"${PROJECT}\", \"spec_version_id\": \"${SPEC}\", \"target_platform\": \"claude_code\"}" | field id)"
echo "compile run ${COMPILE}: pending"
wait_for 120 "compile run ${COMPILE} completed" compile_is "${COMPILE}" completed
attempts="$(sql "SELECT status || ', attempt ' || attempts FROM jobs WHERE compilation_id = '${COMPILE}'")"
JOB="$(sql "SELECT id FROM jobs WHERE compilation_id = '${COMPILE}'")"
dc logs --no-log-prefix compile-worker | tr -d '\r' | grep -F "${JOB}" | cut -c1-160
pass "compile run ${COMPILE} completed (job: ${attempts})"

# ---------------------------------------------------------------- 4. package and download
step "4. the package is in SeaweedFS; an admin's presigned link downloads it from this machine"
row="$(sql "SELECT object_key || ' ' || size_bytes || ' ' || checksum FROM compilation_packages WHERE compilation_id = '${COMPILE}'")"
[ -n "${row}" ] || fail "no compilation_packages row: was the package uploaded?"
read -r KEY SIZE SUM <<< "${row}"
echo "stored: skillforge-packages/${KEY} (${SIZE} bytes)"
# Backend's first-admin bootstrap (python -m backend.app.admin) refuses once any admin exists, so it can't
# make a throwaway admin on a used stack: the check registers a user, promotes it in SQL, then deletes it.
ADMIN_EMAIL="integration-check-$(date +%s)-$$@example.com"
PASSWORD="check-$(date +%s)-$$-$RANDOM$RANDOM"
api_token "${ADMIN_EMAIL}" "${PASSWORD}" > /dev/null  # registers it
sql "UPDATE users SET role = 'admin' WHERE email = '${ADMIN_EMAIL}'" > /dev/null
TOKEN="$(api_token "${ADMIN_EMAIL}" "${PASSWORD}")"
[ -n "${TOKEN}" ] || fail "could not sign in as the admin ${ADMIN_EMAIL}"
code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 -X POST "${WEB}/api/v1/runs/${COMPILE}/download-link")"
[ "${code}" = 401 ] || fail "a download link without a token answered ${code}, not 401"
# The admin's token, from a mode-600 header file like the others: never on a command line.
: > "${ADMIN_HEADERS}"
chmod 600 "${ADMIN_HEADERS}"
printf 'Authorization: Bearer %s\n' "${TOKEN}" > "${ADMIN_HEADERS}"
unset TOKEN
curl -fsS --max-time 10 -X POST -H "@${ADMIN_HEADERS}" "${WEB}/api/v1/runs/${COMPILE}/download-link" > "${WORK}/link.json"
URL="$(field download_url < "${WORK}/link.json")"
case "${URL}" in
  "${S3_PUBLIC}"/*) ;;
  *) fail "the link is not signed for S3_PUBLIC_ENDPOINT (${S3_PUBLIC})" ;;
esac
[ "$(field checksum < "${WORK}/link.json")" = "${SUM}" ] || fail "the link's checksum differs from the stored one"
echo "link: ${URL%%\?*}?<signature> (expires in $(field expires_in < "${WORK}/link.json") s)"
# s3_get URL CURL-ARGS...: fetches a download link the way this machine can reach it.
S3_HEADERS="${WORK}/s3-headers"
: > "${S3_HEADERS}"
chmod 600 "${S3_HEADERS}"
host_path="${URL#*://}"
LINK_HOST="${host_path%%/*}"
if [ -n "${CODESPACE_NAME:-}" ] && [ -n "${GITHUB_TOKEN:-}" ] \
  && [[ "${LINK_HOST}" == *".${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}" ]]; then
  # A Private forwarded port answers a script only with the codespace's token (GitHub's docs,
  # "Using command-line tools and REST clients to access ports"). Unsigned by the link, so allowed.
  printf 'X-Github-Token: %s\n' "${GITHUB_TOKEN}" > "${S3_HEADERS}"
  echo "codespace: the link goes through GitHub's port forwarder (Private port, with this codespace's token)"
fi
# With CHECK_S3_DIRECT, S3_VIA says how the simulated forwarder hands the request on: "host" keeps
# the link's host in Host; "forwarded" puts the store's own address in Host and the link's host in
# X-Forwarded-Host; "lost" drops the link's host altogether (the signature must then fail).
S3_VIA=host
s3_get() {
  local url="$1"
  shift
  if [ -n "${CHECK_S3_DIRECT:-}" ]; then
    local rest="${url#*://}"
    rest="/${rest#*/}"
    local -a via
    case "${S3_VIA}" in
      host) via=(-H "Host: ${LINK_HOST}" -H "X-Forwarded-Proto: https") ;;
      forwarded) via=(-H "X-Forwarded-Host: ${LINK_HOST}" -H "X-Forwarded-Proto: https") ;;
      lost) via=() ;;
    esac
    curl "${via[@]}" "$@" "http://${CHECK_S3_DIRECT}${rest}"
  else
    curl -H "@${S3_HEADERS}" "$@" "${url}"
  fi
}
[ -z "${CHECK_S3_DIRECT:-}" ] \
  || echo "simulated forwarder: sending to http://${CHECK_S3_DIRECT} with Host: ${LINK_HOST}"
s3_get "${URL}" -fsS --max-time 30 -o "${WORK}/package.zip" -w 'download: HTTP %{http_code}, %{size_download} bytes\n'
if [ -n "${CHECK_S3_DIRECT:-}" ]; then
  # GitHub doesn't document which header carries the public host on to the codespace; both work.
  S3_VIA=forwarded
  code="$(s3_get "${URL}" -sS -o /dev/null -w '%{http_code}' --max-time 10)"
  [ "${code}" = 200 ] || fail "with the link's host in X-Forwarded-Host only, the store answered ${code}, not 200"
  S3_VIA=lost
  code="$(s3_get "${URL}" -sS -o /dev/null -w '%{http_code}' --max-time 10)"
  [ "${code}" = 403 ] || fail "without the link's host, the store answered ${code}, not 403: the test proves nothing"
  S3_VIA=host
  echo "simulated forwarder: host in Host 200, in X-Forwarded-Host 200, lost 403"
fi
got="$("${PY}" -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "${WORK}/package.zip")"
[ "${got}" = "${SUM}" ] || fail "the downloaded file's sha256 is ${got}, not ${SUM}"
"${PY}" -c 'import sys, zipfile; print("files:", ", ".join(zipfile.ZipFile(sys.argv[1]).namelist()))' "${WORK}/package.zip"
code="$(s3_get "${URL/X-Amz-Expires=/X-Amz-Expires=1}" -sS -o /dev/null -w '%{http_code}' --max-time 10)"
rm -f "${S3_HEADERS}"
[ "${code}" = 403 ] || fail "a changed link answered ${code}, not 403"
pass "package downloaded from ${S3_PUBLIC} with sha256 ${SUM:0:16}...; no token: 401; changed link: 403"

if [ "${KILL}" = 0 ]; then
  printf '\nintegration check: passed (without the crash tests; add --kill for them)\n'
  exit 0
fi

# ---------------------------------------------------------------- 5. kill the RQ worker
step "5. the RQ worker is killed mid-job"
# The job locks its project's row (FOR UPDATE) before it writes the spec version. FOR NO KEY UPDATE
# blocks that, but not the API's insert of the run (its foreign-key check needs only KEY SHARE).
hold_lock "SELECT 1 FROM projects WHERE id = '${PROJECT}' FOR NO KEY UPDATE"
DESIGN2="$(post /api/v1/design-runs "$(design_body "${PROJECT}")" | field id)"
wait_for 60 "design run ${DESIGN2} running" design_is "${DESIGN2}" running
wait_for 60 "the job waiting on the lock" blocked_on_lock
echo "design run ${DESIGN2}: $(design_status "${DESIGN2}"), its job waiting on the project row's lock (pipeline done, spec not yet saved)"
crash worker "bin/rq worker"
killed_at=${SECONDS}
release_lock
sleep 5
echo "after the kill: design run ${DESIGN2} is $(design_status "${DESIGN2}"); worker restarts: $(docker inspect --format '{{.RestartCount}}' "$(dc ps -q worker | tr -d '\r')")"
wait_for 180 "the worker back and healthy" healthy worker
echo "worker healthy again after $((SECONDS - killed_at)) s"
wait_for 300 "the abandoned design run marked failed" design_is "${DESIGN2}" failed
get "/api/v1/design-runs/${DESIGN2}" > "${WORK}/design2.json"
echo "design run ${DESIGN2}: failed after $((SECONDS - killed_at)) s, error_code $(field error_code < "${WORK}/design2.json"): $(field user_message < "${WORK}/design2.json")"
[ "$(field error_code < "${WORK}/design2.json")" = worker_failure ] || fail "error_code is not worker_failure"
dc logs --no-log-prefix worker | tr -d '\r' | grep -E 'AbandonedJobError' | tail -n 1 | cut -c1-170
[ -z "$(sql "SELECT id FROM spec_versions WHERE project_id = '${PROJECT}' AND id <> '${SPEC}'")" ] \
  || fail "the killed job left a spec version behind"
pass "killed mid-job: worker restarted by Docker; run ${DESIGN2} failed (worker_failure), nothing half-written, not retried"

# ---------------------------------------------------------------- 6. kill the compile worker
step "6. the compile worker is killed mid-job (recovery waits for the 300 s limit + 30 s)"
# The executor reads the run's artifacts rows first thing; the API never touches that table.
hold_lock "LOCK TABLE artifacts IN ACCESS EXCLUSIVE MODE"
COMPILE2="$(post /api/v1/runs "{\"project_id\": \"${PROJECT}\", \"spec_version_id\": \"${SPEC}\", \"target_platform\": \"codex\"}" | field id)"
JOB2=""
wait_for 60 "compile job claimed" sql_true "SELECT count(*) = 1 FROM jobs WHERE compilation_id = '${COMPILE2}' AND status = 'running'"
JOB2="$(sql "SELECT id FROM jobs WHERE compilation_id = '${COMPILE2}'")"
wait_for 60 "the executor waiting on the lock" blocked_on_lock
echo "compile run ${COMPILE2}: job ${JOB2} $(sql "SELECT status || ', attempt ' || attempts FROM jobs WHERE id = '${JOB2}'"), executor waiting on the artifacts lock"
crash compile-worker "backend.app."
killed_at=${SECONDS}
release_lock
wait_for 120 "the compile worker back and healthy" healthy compile-worker
echo "compile worker healthy again after $((SECONDS - killed_at)) s; job: $(sql "SELECT status || ', attempt ' || attempts FROM jobs WHERE id = '${JOB2}'")"
wait_for 480 "compile run ${COMPILE2} completed after recovery" compile_is "${COMPILE2}" completed
final="$(sql "SELECT status || ', attempt ' || attempts FROM jobs WHERE id = '${JOB2}'")"
echo "compile run ${COMPILE2}: completed $((SECONDS - killed_at)) s after the kill (job: ${final})"
dc logs --no-log-prefix compile-worker | tr -d '\r' | grep -F "${JOB2}" | cut -c1-170
[ "${final}" = "completed, attempt 2" ] || fail "expected the job completed on attempt 2, got: ${final}"
[ -n "$(sql "SELECT id FROM compilation_packages WHERE compilation_id = '${COMPILE2}'")" ] || fail "no package after the retry"
pass "killed mid-job: compile worker restarted; job recovered after its time limit, retried, completed on attempt 2, package stored"

printf '\nintegration check: passed (with the crash tests)\n'

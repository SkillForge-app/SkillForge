#!/usr/bin/env bash
# A local test of the kb-ingest host script (terraform/files/kb-ingest-command.sh) and its container steps
# (terraform/files/kb-ingest-steps.py), against a throwaway stack on this machine: no AWS, no staging, and no crawl
# (kb-sources' apply runs on an internal network, so every fetch fails). README.md, "Knowledge-base ingest".
#
#   bash devops/aws/test-kb-ingest.sh [DATA_REF] [WORKER_IMAGE]      (KB_TEST_KEEP=1 keeps the outputs)
#
#   DATA_REF      the git ref whose data/ plays the release's (default origin/Data-Engineering: DE's ingest, #231,
#                 and the starter seed, #230, before they reach main)
#   WORKER_IMAGE  a worker image built from compose.yaml (default skillforge-worker:local)
#
# The stack: compose project `kbtest`, a postgres of the pinned image with DE's schema (as compose.yaml builds it),
# a stand-in `worker` container of WORKER_IMAGE (only its image and its /models volume are used), the starter seed
# loaded as the owner, and a deploy dir with a release v0.0.1 and a production.env of random passwords. Checked:
#   crawler-role: a dry run changes nothing; apply creates skillforge_crawler, which can then log in and run
#     knowledge.record_document_version();
#   kb-sources dry run: the deny-list volume is created empty, then reused; the seed's active config is seen; the
#     database is the same afterwards; the run's network is gone and postgres is back on its own network only;
#   kb-sources apply with no internet (an internal network: nothing is fetched from anywhere): the seed is removed
#     first, the ingest finds nothing, the seed is loaded again (reseeded=1), no crawled source is lost;
#   refusals (exit 3, nothing changed): a release without the ingest, the lock held, no CRAWLER_DB_PASSWORD, memory;
#   stdout has only kb-ingest lines, and no password is in the output or the host log.
# Everything it made is removed at the end (containers, networks and volumes of project kbtest).
# shellcheck disable=SC2016 # each check is a string that check() evals: its variables expand when it runs
set -euo pipefail
export MSYS_NO_PATHCONV=1

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DATA_REF="${1:-origin/Data-Engineering}"
IMAGE="${2:-skillforge-worker:local}"
PROJECT=kbtest
HOST_SCRIPT="${ROOT}/devops/aws/terraform/files/kb-ingest-command.sh"
STEPS="${ROOT}/devops/aws/terraform/files/kb-ingest-steps.py"
PG_IMAGE="$(sed -n -E 's/^ +image: (pgvector\/pgvector:[^ ]+).*/\1/p' "${ROOT}/compose.yaml" | head -n 1)"
[ -n "${PG_IMAGE}" ] || { echo "test-kb-ingest: no pgvector image in compose.yaml" >&2; exit 2; }
PYTHON=python3
"${PYTHON}" -c 'print(1)' > /dev/null 2>&1 || PYTHON=python

native() { if command -v cygpath > /dev/null 2>&1; then cygpath -m "$1"; else printf '%s\n' "$1"; fi; }
pass=0 fail=0
check() { # check <description> <command...>
  local what="$1"
  shift
  if "$@"; then
    pass=$((pass + 1))
    echo "  ok    ${what}"
  else
    fail=$((fail + 1))
    echo "  FAIL  ${what}"
  fi
}
has() { grep -qx "kb-ingest: $1" "$2"; }

T="$(mktemp -d)"
DIR="${T}/deploy"
cleanup() {
  docker ps -aq --filter "label=com.docker.compose.project=${PROJECT}" | xargs -r docker rm -f > /dev/null 2>&1 || true
  docker network rm "${PROJECT}-kb-ingest" "${PROJECT}_default" > /dev/null 2>&1 || true
  docker volume rm "${PROJECT}_models" "${PROJECT}_pgdata" "${PROJECT}_scraping-deny-list" > /dev/null 2>&1 || true
  if [ -n "${KB_TEST_KEEP:-}" ] && [ -d "${T}" ]; then echo "test-kb-ingest: outputs kept in ${T}"; else rm -rf "${T}"; fi
}
trap cleanup EXIT
KEEP="${KB_TEST_KEEP:-}"
KB_TEST_KEEP="" cleanup
KB_TEST_KEEP="${KEEP}"
T="$(mktemp -d)"
DIR="${T}/deploy"

echo "test-kb-ingest: data/ from ${DATA_REF}, worker image ${IMAGE}, ${PG_IMAGE%@*}"
docker image inspect "${IMAGE}" > /dev/null || { echo "test-kb-ingest: no image ${IMAGE}: build it (compose.yaml)" >&2; exit 2; }

# ---------------------------------------------------------------- the deploy dir, as on the host
REL="${DIR}/releases/v0.0.1"
mkdir -p "${REL}/devops/scraping/init" "${DIR}/state" "${DIR}/releases/v0.0.2/data"
git -C "$(native "${ROOT}")" archive "${DATA_REF}" data | tar -x -C "${REL}"
cp "${ROOT}/devops/scraping/init/db-init.sh" "${REL}/devops/scraping/init/"
echo v0.0.1 > "${DIR}/state/current"
OWNER_PW="$(od -An -tx1 -N24 /dev/urandom | tr -d ' \n')"
CRAWLER_PW="$(od -An -tx1 -N24 /dev/urandom | tr -d ' \n')"
(umask 077 && printf 'APP_ENV=staging\nPOSTGRES_PASSWORD=%s\nCRAWLER_DB_PASSWORD=%s\n' "${OWNER_PW}" "${CRAWLER_PW}" > "${DIR}/production.env")
printf 'MemTotal:        2000000 kB\nMemAvailable:    1200000 kB\nSwapTotal:       2000000 kB\nSwapFree:        2000000 kB\n' > "${T}/meminfo"
(umask 077 && printf 'POSTGRES_PASSWORD=%s\n' "${OWNER_PW}" > "${T}/pg.env")
(umask 077 && printf 'DATABASE_URL=postgresql://skillforge:%s@postgres:5432/skillforge\nPYTHONPATH=/release/data\n' "${OWNER_PW}" > "${T}/owner-url.env")

# ---------------------------------------------------------------- the stack
labels() { printf -- '--label com.docker.compose.project=%s --label com.docker.compose.service=%s' "${PROJECT}" "$1"; }
docker network create "${PROJECT}_default" > /dev/null
# shellcheck disable=SC2046 # labels() prints four separate words on purpose
docker run -d --name "${PROJECT}-postgres-1" $(labels postgres) --network "${PROJECT}_default" --network-alias postgres \
  --env-file "$(native "${T}/pg.env")" -e POSTGRES_USER=skillforge -e POSTGRES_DB=skillforge \
  -v "${PROJECT}_pgdata:/var/lib/postgresql" \
  -v "$(native "${ROOT}/devops/compose/postgres-initdb"):/docker-entrypoint-initdb.d:ro" \
  -v "$(native "${REL}/data/db"):/skillforge/data-db:ro" "${PG_IMAGE}" > /dev/null
for _ in $(seq 1 60); do
  docker exec "${PROJECT}-postgres-1" pg_isready -h 127.0.0.1 -U skillforge -d skillforge > /dev/null 2>&1 && break
  sleep 2
done
docker exec "${PROJECT}-postgres-1" pg_isready -h 127.0.0.1 -U skillforge -d skillforge > /dev/null
# shellcheck disable=SC2046
docker run -d --name "${PROJECT}-worker-1" $(labels worker) --network none -v "${PROJECT}_models:/models:ro" \
  --entrypoint sleep "${IMAGE}" infinity > /dev/null
sql() { docker exec "${PROJECT}-postgres-1" psql -U skillforge -d skillforge --no-psqlrc -tAc "$1"; }
docker run --rm --network "${PROJECT}_default" --env-file "$(native "${T}/owner-url.env")" \
  -v "$(native "${REL}/data"):/release/data:ro" -w /release --entrypoint python "${IMAGE}" \
  -m skillforge_data.seed_knowledge --apply > "${T}/seed.log" 2>&1 \
  || { tail -n 20 "${T}/seed.log"; echo "test-kb-ingest: the starter seed did not load" >&2; exit 2; }
SEED_CHUNKS="$(sql "SELECT count(*) FROM knowledge.knowledge_chunks")"
echo "test-kb-ingest: stack up, starter seed loaded (${SEED_CHUNKS} visible chunks)"

kb() { # kb <name> <command> <limit> <apply>: the host script as on the host (minus the root part), output in T/<name>
  local name="$1" rc=0
  shift
  env SKILLFORGE_KB_AS_USER=1 SKILLFORGE_KB_DIR="${DIR}" SKILLFORGE_KB_PROJECT="${PROJECT}" \
    SKILLFORGE_KB_STEPS_FILE="${STEPS}" SKILLFORGE_KB_MEMINFO="${MEMINFO:-${T}/meminfo}" SKILLFORGE_KB_PYTHON="${PYTHON}" \
    bash "${HOST_SCRIPT}" "$@" > "${T}/${name}.out" 2> "${T}/${name}.err" || rc=$?
  echo "${rc}" > "${T}/${name}.rc"
}
rc_is() { [ "$(cat "${T}/$1.rc")" = "$2" ]; }
db_state() { sql "SELECT (SELECT count(*) FROM knowledge.chunks) || ',' || (SELECT count(*) FROM knowledge.sources) || ',' || (SELECT count(*) FROM knowledge.active_config) || ',' || (SELECT count(*) FROM knowledge.crawl_runs)"; }
no_leftovers() {
  ! docker network inspect "${PROJECT}-kb-ingest" > /dev/null 2>&1 \
    && [ ! -d "${DIR}/state/lock" ] \
    && [ "$(docker inspect "${PROJECT}-postgres-1" | "${PYTHON}" -c 'import json,sys; print(",".join(sorted(json.load(sys.stdin)[0]["NetworkSettings"]["Networks"])))')" = "${PROJECT}_default" ]
}

echo "crawler-role"
kb role-dry crawler-role 5 false
check "dry run: exit 0, role_exists=0, status=dry_run" eval 'rc_is role-dry 0 && has role_exists=0 "${T}/role-dry.out" && has status=dry_run "${T}/role-dry.out"'
check "dry run: the role was not created" test "$(sql "SELECT count(*) FROM pg_roles WHERE rolname = 'skillforge_crawler'")" = 0
kb role-apply crawler-role 5 true
check "apply: exit 0, status=applied, crawler_login=ok" eval 'rc_is role-apply 0 && has status=applied "${T}/role-apply.out" && has crawler_login=ok "${T}/role-apply.out"'
check "apply: grants on DE's knowledge tables" eval 'grep -qE "^kb-ingest: grants=([7-9]|[1-9][0-9])$" "${T}/role-apply.out"'
check "apply: EXECUTE on knowledge.record_document_version (the pipeline calls it for every page)" test "$(sql "SELECT bool_and(has_function_privilege('skillforge_crawler', p.oid, 'EXECUTE')) FROM pg_proc p WHERE p.pronamespace = 'knowledge'::regnamespace AND p.proname = 'record_document_version'")" = t
check "no run network, no lock, postgres on its own network only" no_leftovers

echo "kb-sources, dry run"
BEFORE="$(db_state)"
kb dry1 kb-sources 5 false
check "exit 0, status=dry_run" eval 'rc_is dry1 0 && has status=dry_run "${T}/dry1.out"'
check "the deny-list volume was created empty" eval 'has deny_list_volume=created_empty "${T}/dry1.out" && has deny_list_entries=0 "${T}/dry1.out"'
check "the manifest: 5 urls, 0 deny-listed, 0 seed pages" eval 'has urls=5 "${T}/dry1.out" && has deny_listed=0 "${T}/dry1.out" && has seed_overlap=0 "${T}/dry1.out"'
check "active_config=seed, and the seed's removal would take its ${SEED_CHUNKS} chunks" eval 'has active_config=seed "${T}/dry1.out" && has "seed_chunks_removed=${SEED_CHUNKS}" "${T}/dry1.out" && has "seed_chunks_before=${SEED_CHUNKS}" "${T}/dry1.out"'
check "the database is the same afterwards (${BEFORE})" test "$(db_state)" = "${BEFORE}"
check "nothing was fetched (no ingest ran)" eval '! grep -q "^kb-ingest: ingest_exit=" "${T}/dry1.out"'
check "no run network, no lock, postgres on its own network only" no_leftovers
kb dry2 kb-sources 3 false
check "second dry run: exit 0, the deny-list volume is reused, urls=3" eval 'rc_is dry2 0 && has deny_list_volume=existing "${T}/dry2.out" && has urls=3 "${T}/dry2.out"'

echo "kb-sources, apply with no internet (every fetch fails: nothing is crawled, the starter seed comes back)"
BEFORE_CRAWL="$(sql "SELECT count(DISTINCT d.source_id) FROM knowledge.documents d WHERE d.pipeline_version <> 'ai-fixture-passages-1'")"
SKILLFORGE_KB_OFFLINE=1 kb offline-apply kb-sources 2 true
check "the seed was removed first (${SEED_CHUNKS} chunks), then the ingest ran" eval 'has "seed_chunks_removed=${SEED_CHUNKS}" "${T}/offline-apply.out" && has seed_remove_exit=0 "${T}/offline-apply.out" && grep -qE "^kb-ingest: ingest_exit=[01]$" "${T}/offline-apply.out"'
check "nothing visible after the ingest, so the seed came back: reseeded=1, ${SEED_CHUNKS} visible" eval 'has reseeded=1 "${T}/offline-apply.out" && has "visible_chunks_after=${SEED_CHUNKS}" "${T}/offline-apply.out" && has "seed_chunks_after=${SEED_CHUNKS}" "${T}/offline-apply.out"'
check "the counts before and after are printed" eval 'grep -q "^kb-ingest: crawl_sources_before=" "${T}/offline-apply.out" && grep -q "^kb-ingest: crawl_sources_after=" "${T}/offline-apply.out" && grep -q "^kb-ingest: crawl_chunks_after=" "${T}/offline-apply.out"'
check "no crawled source was lost" test "$(sql "SELECT count(DISTINCT d.source_id) FROM knowledge.documents d WHERE d.pipeline_version <> 'ai-fixture-passages-1'")" -ge "${BEFORE_CRAWL}"
check "the starter seed is what the view shows again" test "$(sql "SELECT count(*) FROM knowledge.knowledge_chunks")" = "${SEED_CHUNKS}"
check "no run network, no lock, postgres on its own network only" no_leftovers
BEFORE="$(db_state)"

echo "refusals (exit 3, nothing changed)"
echo v0.0.2 > "${DIR}/state/current"
kb old-release kb-sources 5 false
check "a release without ingest.py, seed_knowledge.py and kb-sources.tsv" eval 'rc_is old-release 3 && has status=refused "${T}/old-release.out" && grep -q "has no data/skillforge_data/ingest.py" "${T}/old-release.out"'
echo v0.0.1 > "${DIR}/state/current"
mkdir "${DIR}/state/lock" && echo $$ > "${DIR}/state/lock/pid"
kb locked kb-sources 5 false
check "the lock held by a running deploy" eval 'rc_is locked 3 && grep -q "is running (pid $$)" "${T}/locked.out" && [ -d "${DIR}/state/lock" ]'
rm -rf "${DIR}/state/lock"
cp "${DIR}/production.env" "${T}/production.env.keep"
grep -v '^CRAWLER_DB_PASSWORD=' "${T}/production.env.keep" > "${DIR}/production.env"
kb no-password kb-sources 5 false
check "no CRAWLER_DB_PASSWORD in production.env" eval 'rc_is no-password 3 && grep -q "has no CRAWLER_DB_PASSWORD" "${T}/no-password.out"'
cp "${T}/production.env.keep" "${DIR}/production.env"
printf 'MemAvailable:     300000 kB\nSwapFree:        2000000 kB\n' > "${T}/meminfo-low"
MEMINFO="${T}/meminfo-low" kb low-memory kb-sources 5 false
check "the host short of memory" eval 'rc_is low-memory 3 && grep -q "short of memory" "${T}/low-memory.out"'
check "the database is still the same (${BEFORE})" test "$(db_state)" = "${BEFORE}"
check "no run network, no lock, postgres on its own network only" no_leftovers

echo "output"
check "stdout has only kb-ingest lines" eval '! cat "${T}"/*.out | grep -vE "^kb-ingest(-host)?: "'
check "no password in any output or host log" eval '! grep -rqF -e "${OWNER_PW}" -e "${CRAWLER_PW}" "${T}"/*.out "${T}"/*.err "${DIR}/logs"'
check "the host logs are mode 600 (Linux only)" eval '[ "$(uname -s)" != Linux ] || [ -z "$(find "${DIR}/logs" -type f -perm /077)" ]'

echo "test-kb-ingest: ${pass} passed, ${fail} failed"
[ "${fail}" = 0 ]

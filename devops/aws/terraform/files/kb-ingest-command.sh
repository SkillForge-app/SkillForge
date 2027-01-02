#!/usr/bin/env bash
# The body of the SSM document skillforge-staging-kb-ingest (ssm.tf; devops/aws/README.md, "Knowledge-base ingest").
# Runs on the staging host as root, from SSM Run Command, with three arguments the document has already checked
# against its allowedPattern, and checked again here:
#
#   <kb-sources|crawler-role> <limit 1-999> <true|false>
#
#   kb-sources    Data Engineering's ingest of the release's data/seed/kb-sources.tsv into the knowledge base, after
#                 removing the starter seed (files/kb-ingest-steps.py), as the skillforge_crawler role
#   crawler-role  create or refresh skillforge_crawler with the release's devops/scraping/init/db-init.sh (least
#                 privilege: the knowledge tables DE writes, nothing else), as the database owner
#   true|false    apply; false is a dry run, which writes nothing to the database
#
# Each one runs in ONE one-off container on a network made for this run (below), as the skillforge user, under
# deploy.sh's own lock (so a deploy and an ingest never overlap), with a memory, CPU and time limit so it cannot take
# the site down (t3.small: 2 GiB and a swap file). Secrets come from ~skillforge/skillforge/production.env (written by
# every deploy-staging run from Parameter Store) into a mode-600 env file, and are never printed or put on a command
# line.
#
# Output. stdout has only `kb-ingest: <key>=<value>` lines (counts, timings, fixed words) and `kb-ingest-host:` notes;
# the kb-ingest workflow shows only the first kind, for listed keys. The containers' own logs go to the private
# ~skillforge/skillforge/logs/kb-ingest-<UTC time>.log (mode 600), never to SSM or GitHub.
#
# Exit: 0 done (dry run passed, or the ingest ended succeeded/partial); 1 failed; 2 active_config is another config
# (nothing removed or fetched); 3 refused before anything changed; 4 timed out (the container was removed);
# 5 fewer crawled sources after the run than before (must never happen).
#
# Never use two opening braces in this file: SSM would substitute them (ssm.tf checks).
set -euo pipefail
# The system directories first; the caller's PATH after them (SSM's is minimal; the local test's has docker).
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin${PATH:+:${PATH}}"

COMMAND="${1:-}" LIMIT="${2:-}" APPLY="${3:-}"
USER_NAME=skillforge
# Overridable only for devops/aws/test-kb-ingest.sh; the SSM document sets none of them.
PROJECT="${SKILLFORGE_KB_PROJECT:-skillforge}"
STEPS="${SKILLFORGE_KB_STEPS_FILE:-/usr/local/lib/skillforge/kb-ingest-steps.py}"
MEMINFO="${SKILLFORGE_KB_MEMINFO:-/proc/meminfo}"
PYTHON="${SKILLFORGE_KB_PYTHON:-python3}"
TIMEOUT_S="${SKILLFORGE_KB_TIMEOUT:-2700}"      # 45 minutes; the SSM document allows 60
# 1: the run's network is internal for kb-sources too (no internet: every fetch fails). The test's apply path only.
OFFLINE="${SKILLFORGE_KB_OFFLINE:-0}"
# The one-off container. The worker itself may use 2 GiB (compose.yaml); this one gets 1 GiB and no swap, the lowest
# CPU weight and the highest OOM score, so under pressure the kernel kills it, not the site.
MEM_LIMIT=1g
MIN_AVAILABLE_MIB=400      # MemAvailable before it starts
MIN_HEADROOM_MIB=1200      # MemAvailable + SwapFree before it starts
TAG_RE='^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-rc\.[1-9][0-9]*)?$'

out() { printf 'kb-ingest: %s=%s\n' "$1" "$2"; }
say() { printf 'kb-ingest-host: %s\n' "$*"; }
refuse() {
  say "REFUSED, nothing was changed: $*"
  out status refused
  exit 3
}

case "${COMMAND}" in kb-sources | crawler-role) ;; *) refuse "command '${COMMAND}' is not kb-sources or crawler-role" ;; esac
[[ "${LIMIT}" =~ ^[1-9][0-9]{0,2}$ ]] || refuse "limit '${LIMIT}' is not 1-999"
case "${APPLY}" in true | false) ;; *) refuse "apply '${APPLY}' is not true or false" ;; esac

# ---------------------------------------------------------------- as root: hand over to the skillforge user
# deploy.sh's lock holds the pid of a skillforge process, and deploy.sh (as skillforge) checks it with kill -0: so
# the lock must be taken by a skillforge process, not by root.
if [ "$(id -u)" = 0 ] && [ -z "${SKILLFORGE_KB_AS_USER:-}" ]; then
  [ -f /var/lib/skillforge/bootstrap-done ] \
    || refuse "the host's first boot has not finished: see /var/log/skillforge-user-data.log (Session Manager)"
  HANDOVER="$(mktemp -d)"
  chmod 711 "${HANDOVER}"
  trap 'rm -rf "${HANDOVER}"' EXIT
  install -m 0644 "$0" "${HANDOVER}/kb-ingest.sh"
  rc=0
  sudo -u "${USER_NAME}" -H -- env SKILLFORGE_KB_AS_USER=1 bash "${HANDOVER}/kb-ingest.sh" \
    "${COMMAND}" "${LIMIT}" "${APPLY}" || rc=$?
  exit "${rc}"
fi

# ---------------------------------------------------------------- as skillforge
umask 077
export MSYS_NO_PATHCONV=1            # the local test runs this in Git Bash; nothing on Linux
native() { if command -v cygpath > /dev/null 2>&1; then cygpath -m "$1"; else printf '%s\n' "$1"; fi; }
DIR="${SKILLFORGE_KB_DIR:-${HOME}/skillforge}"
STATE="${DIR}/state"
ENV_FILE="${DIR}/production.env"
STARTED="${SECONDS}"
MODE=dry-run
[ "${APPLY}" = true ] && MODE=apply
out command "${COMMAND}"
out mode "${MODE}"

[ -d "${STATE}" ] || refuse "no ${STATE}: nothing has been deployed here"
[ -f "${ENV_FILE}" ] || refuse "no ${ENV_FILE}: run deploy-staging (any action writes it)"
mkdir -p "${DIR}/logs"
LOG="${DIR}/logs/kb-ingest-$(date -u +%Y%m%dT%H%M%SZ).log"
: > "${LOG}"
chmod 600 "${LOG}"
say "the containers' logs: ${LOG}"

# ---------------------------------------------------------------- deploy.sh's lock, and the cleanup
WORK="$(mktemp -d)"
NET="${PROJECT}-kb-ingest"
NAME="${PROJECT}-kb-ingest-$$"
PG=""
LOCKED=0
# shellcheck disable=SC2317,SC2329 # called by the EXIT trap
cleanup() {
  docker rm -f "${NAME}" > /dev/null 2>&1 || true
  if [ -n "${PG}" ]; then docker network disconnect -f "${NET}" "${PG}" > /dev/null 2>&1 || true; fi
  docker network rm "${NET}" > /dev/null 2>&1 || true
  rm -rf "${WORK}"
  if [ "${LOCKED}" = 1 ] && [ "$(cat "${STATE}/lock/pid" 2> /dev/null || true)" = "$$" ]; then
    rm -rf "${STATE}/lock"
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

if ! mkdir "${STATE}/lock" 2> /dev/null; then
  pid="$(cat "${STATE}/lock/pid" 2> /dev/null || true)"
  if [ -n "${pid}" ] && kill -0 "${pid}" 2> /dev/null; then
    refuse "a deploy (or another kb-ingest) is running (pid ${pid}); run this again when it is done"
  fi
  say "WARNING: removing a stale lock (pid ${pid:-unknown} is not running), as deploy.sh does"
  rm -rf "${STATE}/lock"
  mkdir "${STATE}/lock" || refuse "can't take the lock ${STATE}/lock"
fi
printf '%s\n' "$$" > "${STATE}/lock/pid"
LOCKED=1

# ---------------------------------------------------------------- the running release
TAG="$(tr -d '\r\n' < "${STATE}/current" 2> /dev/null || true)"
[[ "${TAG}" =~ ${TAG_RE} ]] || refuse "nothing is deployed here (state/current is empty)"
REL="${DIR}/releases/${TAG}"
[ -d "${REL}" ] || refuse "the running release ${TAG} has no checkout in ${REL}"
out release "${TAG}"
if [ "${COMMAND}" = kb-sources ]; then
  for f in data/skillforge_data/ingest.py data/skillforge_data/seed_knowledge.py data/seed/kb-sources.tsv; do
    [ -f "${REL}/${f}" ] \
      || refuse "the running release ${TAG} has no ${f}: deploy a release with DE's ingest (#231) and starter seed (#230) first"
  done
  [ -r "${STEPS}" ] || refuse "no ${STEPS} (the SSM document installs it)"
else
  [ -f "${REL}/devops/scraping/init/db-init.sh" ] || refuse "the running release ${TAG} has no devops/scraping/init/db-init.sh"
fi

# ---------------------------------------------------------------- memory: start only with room to spare
available="$(awk '/^MemAvailable:/ { print int($2 / 1024) }' "${MEMINFO}" 2> /dev/null || true)"
swap_free="$(awk '/^SwapFree:/ { print int($2 / 1024) }' "${MEMINFO}" 2> /dev/null || true)"
if ! [[ "${available}" =~ ^[0-9]+$ && "${swap_free}" =~ ^[0-9]+$ ]]; then
  refuse "can't read MemAvailable and SwapFree in ${MEMINFO}"
fi
out mem_available_mib "${available}"
out swap_free_mib "${swap_free}"
if [ "${available}" -lt "${MIN_AVAILABLE_MIB}" ] || [ $((available + swap_free)) -lt "${MIN_HEADROOM_MIB}" ]; then
  refuse "the host is short of memory (MemAvailable ${available} MiB, SwapFree ${swap_free} MiB; needs ${MIN_AVAILABLE_MIB} and ${MIN_HEADROOM_MIB} together): try when the site is quiet"
fi

# ---------------------------------------------------------------- the running stack's containers, image and volumes
service_container() { # the one running container of a compose service of this project, or nothing
  docker ps -q --filter "label=com.docker.compose.project=${PROJECT}" --filter "label=com.docker.compose.service=$1"
}
inspect() { # inspect <container> <image|models|oom>: one field of docker inspect, read with python (no templates here)
  docker inspect "$1" | "${PYTHON}" -c '
import json, sys
d = json.load(sys.stdin)[0]
if sys.argv[1] == "image":
    print(d["Image"])
elif sys.argv[1] == "models":
    print(next((m.get("Name", "") for m in d["Mounts"] if m.get("Destination") == "/models"), ""))
else:
    print(1 if d["State"].get("OOMKilled") else 0)
' "$2"
}
running_count() { docker ps -q --filter "label=com.docker.compose.project=${PROJECT}" | grep -c . || true; }

PG="$(service_container postgres)"
if [ -z "${PG}" ] || [ "$(wc -l <<< "${PG}")" != 1 ]; then
  PG=""
  refuse "expected one running postgres container in project ${PROJECT}"
fi
SITE_BEFORE="$(running_count)"
out site_containers_before "${SITE_BEFORE}"

# production.env values, read without echo and never printed: read_env NAME
read_env() {
  local line
  line="$(grep -E "^$1=" "${ENV_FILE}" | tail -n 1 || true)"
  line="${line#*=}"
  line="${line#\'}"
  printf '%s' "${line%\'}"
}
CRAWLER_PW="$(read_env CRAWLER_DB_PASSWORD)"
[[ "${CRAWLER_PW}" =~ ^[A-Za-z0-9]{16,}$ ]] \
  || refuse "production.env has no CRAWLER_DB_PASSWORD (letters and digits): run secrets.sh, then deploy-staging status (README.md, Knowledge-base ingest)"

# The network of this run: only postgres is on it (alias postgres), so the one-off container reaches the database
# and, for kb-sources, the internet, but none of the stack's other services (api, redis, objectstore, web): a
# redirect from a crawled site can't reach them. crawler-role needs no internet: its network is internal.
# Left by a run that was killed (the lock is ours, so no other run uses it).
docker network disconnect -f "${NET}" "${PG}" > /dev/null 2>&1 || true
docker network rm "${NET}" > /dev/null 2>&1 || true
if [ "${COMMAND}" = crawler-role ] || [ "${OFFLINE}" = 1 ]; then
  docker network create --internal --label skillforge.kb-ingest=1 "${NET}" > /dev/null
else
  docker network create --label skillforge.kb-ingest=1 "${NET}" > /dev/null
fi
docker network connect --alias postgres "${NET}" "${PG}"

# ---------------------------------------------------------------- crawler-role
if [ "${COMMAND}" = crawler-role ]; then
  PG_IMAGE="$(inspect "${PG}" image)"
  OWNER_PW="$(read_env POSTGRES_PASSWORD)"
  [ -n "${OWNER_PW}" ] || refuse "production.env has no POSTGRES_PASSWORD"
  printf 'PGHOST=postgres\nPGDATABASE=skillforge\nPGUSER=skillforge\nPGPASSWORD=%s\n' "${OWNER_PW}" > "${WORK}/owner.env"
  printf 'PGHOST=postgres\nPGDATABASE=skillforge\nPGUSER=skillforge_crawler\nPGPASSWORD=%s\n' "${CRAWLER_PW}" > "${WORK}/crawler.env"
  printf '%s\n' "${CRAWLER_PW}" > "${WORK}/scraping_db_password"
  unset OWNER_PW
  psql_as() { # psql_as <owner|crawler> <sql>: one value, in a one-off container of the postgres image
    docker run --rm --network "${NET}" --env-file "$(native "${WORK}/$1.env")" --user "$(id -u):$(id -g)" \
      --read-only --cap-drop ALL --security-opt no-new-privileges --memory 128m --pids-limit 32 \
      --entrypoint psql "${PG_IMAGE}" --no-psqlrc -tAc "$2" 2>> "${LOG}"
  }
  exists="$(psql_as owner "SELECT count(*) FROM pg_roles WHERE rolname = 'skillforge_crawler'" || true)"
  [[ "${exists}" =~ ^[01]$ ]] || refuse "can't query the database as its owner (the log: ${LOG})"
  out role_exists "${exists}"
  if [ "${APPLY}" = true ]; then
    rc=0
    docker run --rm --name "${NAME}" --network "${NET}" --env-file "$(native "${WORK}/owner.env")" \
      --user "$(id -u):$(id -g)" --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
      --memory 128m --pids-limit 32 \
      -v "$(native "${WORK}/scraping_db_password"):/run/secrets/scraping_db_password:ro" \
      -v "$(native "${REL}/devops/scraping/init/db-init.sh"):/db-init.sh:ro" \
      --entrypoint sh "${PG_IMAGE}" /db-init.sh > "${WORK}/db-init.out" 2>> "${LOG}" || rc=$?
    cat "${WORK}/db-init.out" >> "${LOG}"
    out db_init_exit "${rc}"
    [ "${rc}" = 0 ] || { out status failed; exit 1; }
    out grants "$(grep -cE '^scraping-db-init: [rvpm] knowledge\.[a-z_]+: (select|insert|update|delete)' "${WORK}/db-init.out" || true)"
  fi
  login="$(psql_as crawler "SELECT 1" || true)"
  out crawler_login "$([ "${login}" = 1 ] && echo ok || echo failed)"
  out seconds_total $((SECONDS - STARTED))
  if [ "${APPLY}" = true ] && [ "${login}" != 1 ]; then out status failed; exit 1; fi
  out status "$([ "${APPLY}" = true ] && echo applied || echo dry_run)"
  exit 0
fi

# ---------------------------------------------------------------- kb-sources
WORKER="$(service_container worker)"
if [ -z "${WORKER}" ] || [ "$(wc -l <<< "${WORKER}")" != 1 ]; then
  refuse "expected one running worker container in project ${PROJECT}"
fi
IMAGE="$(inspect "${WORKER}" image)"
MODELS="$(inspect "${WORKER}" models)"
[[ "${IMAGE}" =~ ^sha256:[0-9a-f]{64}$ ]] || refuse "can't read the running worker's image"
[ -n "${MODELS}" ] || refuse "the running worker has no /models volume"

# The deny list: the scraping-deny-list volume remove-url writes (compose.scraping.yaml), read-only here. If the
# volume does not exist yet it is created empty, with compose's labels so compose adopts it later: an empty list
# means "nothing removed". A volume without its deny-list.txt is an error: an unknown list is never an empty one.
DENY_VOLUME="${PROJECT}_scraping-deny-list"
if docker volume inspect "${DENY_VOLUME}" > /dev/null 2>&1; then
  docker run --rm --network none -v "${DENY_VOLUME}:/deny:ro" --entrypoint test "${IMAGE}" -f /deny/deny-list.txt \
    || refuse "the volume ${DENY_VOLUME} has no deny-list.txt (remove-url writes it): look before anything is crawled"
  out deny_list_volume existing
else
  docker volume create --label "com.docker.compose.project=${PROJECT}" \
    --label com.docker.compose.volume=scraping-deny-list "${DENY_VOLUME}" > /dev/null
  docker run --rm --network none --user 0 -v "${DENY_VOLUME}:/deny" --entrypoint sh "${IMAGE}" -c \
    'install -d -o 10001 -g 10001 -m 0755 /deny && install -o 10001 -g 10001 -m 0644 /dev/null /deny/deny-list.txt'
  out deny_list_volume created_empty
fi

{
  printf 'DATABASE_URL=postgresql://skillforge_crawler:%s@postgres:5432/skillforge\n' "${CRAWLER_PW}"
  printf 'SKILLFORGE_DENY_LIST=/var/lib/skillforge/deny/deny-list.txt\n'
  printf 'SKILLFORGE_MODEL_CACHE=/models\nHF_HUB_OFFLINE=1\nHF_HOME=/tmp/huggingface\n'
  printf 'PYTHONPATH=/release/data\nPYTHONDONTWRITEBYTECODE=1\n'
} > "${WORK}/ingest.env"
unset CRAWLER_PW

# No --rm: after it ends, docker inspect says whether it was OOM-killed; the cleanup removes it.
rc=0
timeout -k 30 "${TIMEOUT_S}" docker run --name "${NAME}" --network "${NET}" --env-file "$(native "${WORK}/ingest.env")" \
  --user 10001:10001 --read-only --tmpfs /tmp:rw,size=256m --cap-drop ALL --security-opt no-new-privileges \
  --memory "${MEM_LIMIT}" --memory-swap "${MEM_LIMIT}" --cpus 1 --cpu-shares 256 --oom-score-adj 800 --pids-limit 256 \
  -v "${MODELS}:/models:ro" \
  -v "$(native "${REL}/data"):/release/data:ro" \
  -v "${DENY_VOLUME}:/var/lib/skillforge/deny:ro" \
  -v "$(native "${STEPS}"):/opt/kb-ingest/steps.py:ro" \
  -w /release --entrypoint python "${IMAGE}" /opt/kb-ingest/steps.py "${MODE}" "${LIMIT}" \
  > "${WORK}/steps.out" 2>> "${LOG}" || rc=$?
# Only the key=value lines go on; anything else the container wrote on stdout goes to the private log.
grep -E '^kb-ingest: [a-z_]+=[A-Za-z0-9_.-]+$' "${WORK}/steps.out" || true
grep -vE '^kb-ingest: [a-z_]+=[A-Za-z0-9_.-]+$' "${WORK}/steps.out" >> "${LOG}" || true

if [ "${rc}" = 124 ] || [ "${rc}" = 137 ] && [ $((SECONDS - STARTED)) -ge "${TIMEOUT_S}" ]; then
  docker stop -t 20 "${NAME}" > /dev/null 2>&1 || true
  say "the container ran past ${TIMEOUT_S} s and was stopped"
  out status timeout
  rc=4
elif [ "$(inspect "${NAME}" oom 2> /dev/null || echo 0)" = 1 ]; then
  say "the container went over ${MEM_LIMIT} and was killed by the kernel"
  out oom_killed 1
  out status failed
  rc=1
fi
SITE_AFTER="$(running_count)"
out site_containers_after "${SITE_AFTER}"
[ "${SITE_AFTER}" -ge "${SITE_BEFORE}" ] || say "WARNING: fewer of the stack's containers are running than before (${SITE_BEFORE} -> ${SITE_AFTER})"
out seconds_total $((SECONDS - STARTED))
say "exit ${rc}"
exit "${rc}"

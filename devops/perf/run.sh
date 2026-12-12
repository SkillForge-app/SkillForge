#!/usr/bin/env bash
# The performance environment (OPS-13): BE-19's load test against a stack sized for load, in fake LLM
# mode, with Prometheus and Grafana. devops/perf/README.md has the baseline and how to compare runs.
#
#   bash devops/perf/run.sh            # the full profile (the baseline's): SSE, 5 users, 180 s
#   bash devops/perf/run.sh short      # the CI profile: SSE, 3 users, 120 s
#   bash devops/perf/run.sh down       # stop a stack kept with PERF_KEEP=1, delete its data volumes
#
# One run: export the pinned backend/ (sources.env), build, start the stack, wait until healthy, CHECK
# FAKE MODE INSIDE THE CONTAINERS (and refuse to run otherwise), run Locust for the profile while
# sampling `docker stats`, wait for the queues to drain, check job integrity and fake mode again, save
# Prometheus query results and a summary, then tear down. Results: devops/perf/results/<time>-<profile>/.
# Exit 0 only when the run met the pass criteria (README.md, "Pass criteria").
#
# There is no live mode and no way to ask for one: any other argument is refused.
#
# Settings (optional; any change to the load makes the run's profile "custom", not comparable):
#   PERF_USERS, PERF_SPAWN_RATE, PERF_RUN_TIME (Locust's --run-time), PERF_MODE (sse | polling)
#   PERF_MIN_REQUESTS   the minimum HTTP request count (default 240: an interim floor, README.md)
#   PERF_BACKEND_REF    another full backend/ commit SHA than sources.env's (also makes the run custom)
#   PERF_KEEP=1         leave the stack up after the run (Grafana on 127.0.0.1:3002); `run.sh down` later
set -euo pipefail
# Git Bash: never rewrite the container paths below (/app/..., /results) into Windows paths.
export MSYS_NO_PATHCONV=1

ROOT="$(git rev-parse --show-toplevel)"
cd "${ROOT}"
PERF=devops/perf
PROJECT=skillforge-perf
# Data volumes: deleted before and after every run, so each run starts from an empty database.
# `models` is not here: it is a sha256-checked download cache, kept between runs.
DATA_VOLUMES=(pgdata redisdata artifacts objectdata promdata grafanadata)

say() { printf 'perf: %s\n' "$*"; }
die() { printf 'perf: ERROR: %s\n' "$*" >&2; exit 1; }

dc() {
  docker compose -p "${PROJECT}" --env-file "${PERF}/perf.env" \
    -f compose.yaml -f "${PERF}/compose.perf.yaml" \
    --profile api --profile worker --profile perf "$@"
}
# With the load generator's profile: only for building and running Locust, never for `up`.
dc_load() { dc --profile perf-load "$@"; }

remove_data() {
  local volume
  for volume in "${DATA_VOLUMES[@]}"; do
    docker volume rm -f "${PROJECT}_${volume}" > /dev/null
  done
}

teardown() {
  say "tearing down (data volumes deleted; the model cache is kept)"
  dc_load down --remove-orphans --timeout 30 > /dev/null 2>&1 || true
  remove_data || true
}

# ---------------------------------------------------------------- arguments
PROFILE="${1:-full}"
[ "$#" -le 1 ] || die "one argument at most: full, short or down"
case "${PROFILE}" in
  full) users=5 spawn=1 runtime=180s mode=sse ;;
  short) users=3 spawn=1 runtime=120s mode=sse ;;
  down)
    # The variables compose interpolates must exist; their values don't matter for `down`.
    export JWT_SECRET_KEY=x SESSION_SECRET_KEY=x POSTGRES_PASSWORD=x OPENROUTER_API_KEY=
    teardown
    exit 0
    ;;
  *) die "unknown argument '${PROFILE}': use full, short or down (there is no live mode)" ;;
esac
custom=""
[ -z "${PERF_USERS:-}${PERF_SPAWN_RATE:-}${PERF_RUN_TIME:-}${PERF_MODE:-}${PERF_BACKEND_REF:-}" ] || custom=1
users="${PERF_USERS:-${users}}"
spawn="${PERF_SPAWN_RATE:-${spawn}}"
runtime="${PERF_RUN_TIME:-${runtime}}"
mode="${PERF_MODE:-${mode}}"
min_requests="${PERF_MIN_REQUESTS:-240}"
case "${mode}" in sse | polling) ;; *) die "PERF_MODE must be sse or polling" ;; esac
[[ "${users}" =~ ^[0-9]+$ && "${min_requests}" =~ ^[0-9]+$ ]] || die "PERF_USERS and PERF_MIN_REQUESTS must be numbers"
[[ "${spawn}" =~ ^[0-9]+([.][0-9]+)?$ ]] || die "PERF_SPAWN_RATE must be a number"
[[ "${runtime}" =~ ^[0-9]+[smh]?$ ]] || die "PERF_RUN_TIME must look like 180s, 3m or 1h"
label="${PROFILE}"
[ -z "${custom}" ] || label="custom"

# ---------------------------------------------------------------- no key reaches docker
# Fake mode is fixed in compose.perf.yaml; dropping the shell's provider keys is the belt to those braces.
for key in $(env | grep -oE '^[A-Z0-9_]*_API_KEY=' | tr -d '=' || true); do
  say "ignoring ${key} from the shell: the perf environment never gets a model provider key"
  unset "${key}"
done
export OPENROUTER_API_KEY=

# ---------------------------------------------------------------- backend/ at the pinned commit
pin="$(grep -E '^PERF_BACKEND_REF=' "${PERF}/sources.env" | tr -d '\r' || true)"
[ "$(printf '%s\n' "${pin}" | grep -c .)" = 1 ] || die "${PERF}/sources.env needs exactly one PERF_BACKEND_REF= line"
ref="${PERF_BACKEND_REF:-${pin#*=}}"
[[ "${ref}" =~ ^[0-9a-f]{40}$ ]] || die "the backend ref must be a full 40-character commit SHA, not '${ref}'"
if ! git cat-file -e "${ref}^{commit}" 2> /dev/null; then
  say "fetching backend commit ${ref:0:12}"
  git fetch --quiet --no-tags --depth=1 origin "${ref}" || die "could not fetch ${ref} from origin"
fi
git cat-file -e "${ref}:backend/performance/locustfile.py" 2> /dev/null \
  || die "backend ${ref:0:12} has no backend/performance/locustfile.py (BE-19)"
src="${PERF}/.work/src"
if [ "$(cat "${src}/backend.ref" 2> /dev/null || true)" != "${ref}" ]; then
  rm -rf "${src:?}/backend"
  mkdir -p "${src}"
  git archive --format=tar "${ref}" backend | tar -x -C "${src}"
  printf '%s\n' "${ref}" > "${src}/backend.ref"
fi
export SKILLFORGE_BACKEND_SRC="./${src}/backend"
# Images of their own (skillforge-api:perf-<sha>, ...): a dev stack's :local images are never replaced.
export SKILLFORGE_IMAGE_TAG="perf-${ref:0:12}"

# ---------------------------------------------------------------- this run's secrets and results
random_hex() { head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'; }
POSTGRES_PASSWORD="$(random_hex)"
JWT_SECRET_KEY="$(random_hex)"
SESSION_SECRET_KEY="$(random_hex)"
export POSTGRES_PASSWORD JWT_SECRET_KEY SESSION_SECRET_KEY
run_id="$(date -u +%Y%m%dT%H%M%SZ)-${label}"
RESULTS="${PERF}/results/${run_id}"
mkdir -p "${RESULTS}"
PERF_UID="$(id -u)"
PERF_GID="$(id -g)"
export PERF_RESULTS_DIR="./${RESULTS}" PERF_MODE="${mode}" PERF_UID PERF_GID

{
  echo "run=${run_id}"
  echo "profile=${label} users=${users} spawn_rate=${spawn} run_time=${runtime} mode=${mode} min_requests=${min_requests}"
  echo "devops_commit=$(git rev-parse HEAD)$([ -z "$(git status --porcelain -- compose.yaml devops ai ':!devops/perf/results' ':!devops/perf/.work')" ] || echo ' (with local changes)')"
  echo "backend_ref=${ref}"
  echo "ai_tree=$(git rev-parse HEAD:ai)"
  echo "host=$(docker info --format '{{.NCPU}} CPUs, {{.MemTotal}} bytes, {{.OperatingSystem}}, {{.KernelVersion}}')"
  echo "docker=$(docker version --format '{{.Server.Version}}'), $(docker compose version --short 2> /dev/null || true)"
} > "${RESULTS}/environment.txt"
cat "${RESULTS}/environment.txt"

if [ "${PERF_KEEP:-0}" != 1 ]; then
  trap teardown EXIT
fi

# ---------------------------------------------------------------- build and start
say "starting from empty data volumes"
dc_load down --remove-orphans --timeout 30 > /dev/null 2>&1 || true
remove_data
say "building (backend ${ref:0:12}, images :${SKILLFORGE_IMAGE_TAG})"
if ! dc_load --progress plain build migrate model-init locust > "${RESULTS}/build.log" 2>&1; then
  tail -n 40 "${RESULTS}/build.log" >&2
  die "build failed (${RESULTS}/build.log)"
fi
# The embedding model, before `up`: a one-off download (sha256-checked, then cached in the models
# volume), retried because a network hiccup there should not cost a whole run.
for attempt in 1 2 3; do
  if dc run --rm model-init > "${RESULTS}/model-init.log" 2>&1; then
    break
  fi
  [ "${attempt}" -lt 3 ] || { tail -n 20 "${RESULTS}/model-init.log" >&2; die "model-init failed 3 times"; }
  say "model-init failed (attempt ${attempt}); retrying"
  sleep 10
done
say "starting the stack"
dc up -d api worker compile-worker prometheus redis-exporter grafana

wait_healthy() {
  local deadline=$((SECONDS + 600)) service id state
  for service in "$@"; do
    while :; do
      id="$(dc ps -q "${service}")"
      state="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "${id}" 2> /dev/null || echo missing)"
      [ "${state}" = healthy ] && break
      case "${state}" in
        unhealthy | exited | dead | missing)
          dc logs --tail 40 "${service}" >&2 || true
          die "${service} is ${state}"
          ;;
      esac
      [ "${SECONDS}" -lt "${deadline}" ] || die "${service} not healthy after 10 minutes (${state})"
      sleep 3
    done
    say "${service}: healthy"
  done
}
wait_healthy api worker compile-worker prometheus grafana

# ---------------------------------------------------------------- fake mode, or no load
fake_check() {
  local when="$1" service ok=1
  for service in api worker compile-worker; do
    if ! dc exec -T "${service}" python - "${service}" < "${PERF}/fake_check.py" 2>&1 \
      | tee -a "${RESULTS}/fake-check.txt"; then
      ok=0
    fi
  done
  if dc logs worker 2> /dev/null | grep -q 'LLM mode FAKE'; then
    echo "fake-check: worker log: OK 'LLM mode FAKE' at startup" | tee -a "${RESULTS}/fake-check.txt"
  else
    echo "fake-check: worker log: FAIL no 'LLM mode FAKE' line at startup" | tee -a "${RESULTS}/fake-check.txt"
    ok=0
  fi
  [ "${ok}" = 1 ] || return 1
  say "fake mode verified (${when})"
}
echo "# before the load" >> "${RESULTS}/fake-check.txt"
fake_check "before the load" || die "fake mode NOT verified: refusing to start the load test (${RESULTS}/fake-check.txt)"

# ---------------------------------------------------------------- load
sample_stats() {
  echo "time,name,cpu,mem"
  while [ ! -f "${RESULTS}/.stop-stats" ]; do
    local ids now
    ids="$(docker ps -q --filter "label=com.docker.compose.project=${PROJECT}")"
    now="$(date -u +%s)"
    # shellcheck disable=SC2086 # one argument per container id
    [ -z "${ids}" ] || docker stats --no-stream --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}}' ${ids} \
      | sed "s/^/${now},/" || true
    sleep 5
  done
}
sample_stats > "${RESULTS}/docker-stats.csv" 2> /dev/null &
sampler=$!

say "load: ${mode}, ${users} users, spawn rate ${spawn}/s, ${runtime} (Grafana: http://127.0.0.1:3002)"
set +e
dc_load run --rm --no-deps -T locust \
  -f /app/backend/performance/locustfile.py,/app/perf/perf_listener.py \
  --headless --host http://127.0.0.1:8019 \
  --users "${users}" --spawn-rate "${spawn}" --run-time "${runtime}" --stop-timeout 150 \
  --csv /results/locust --csv-full-history --html /results/locust.html \
  --logfile /results/locust.log --only-summary < /dev/null
locust_exit=$?
set -e
touch "${RESULTS}/.stop-stats"
wait "${sampler}" || true
rm -f "${RESULTS}/.stop-stats"
say "Locust exited ${locust_exit}"
[ -f "${RESULTS}/run.json" ] || die "Locust wrote no run.json (${RESULTS}/locust.log)"

# ---------------------------------------------------------------- after the load: drained, intact, still fake
psql() { dc exec -T postgres psql -U skillforge -d skillforge -At -F ' ' -c "$1"; }
drained=0
for _ in $(seq 1 40); do
  busy="$(psql "SELECT (SELECT count(*) FROM design_runs WHERE status IN ('queued','running'))
    + (SELECT count(*) FROM compilations WHERE status IN ('pending','running'))
    + (SELECT count(*) FROM jobs WHERE status IN ('queued','running'))" | tr -d '\r')"
  queue="$(dc exec -T redis redis-cli LLEN rq:queue:skills | tr -d '\r')"
  if [ "${busy}" = 0 ] && [ "${queue}" = 0 ]; then
    drained=1
    break
  fi
  sleep 3
done
psql "SELECT 'design_runs', status, count(*) FROM design_runs GROUP BY status
  UNION ALL SELECT 'compilations', status, count(*) FROM compilations GROUP BY status
  UNION ALL SELECT 'jobs', status, count(*) FROM jobs GROUP BY status
  ORDER BY 1, 2" | tr -d '\r' > "${RESULTS}/job-integrity.txt"
failed_jobs="$(awk '$2 == "failed" { n += $3 } END { print n + 0 }' "${RESULTS}/job-integrity.txt")"
say "after the load: drained=${drained}, failed design runs/compilations/jobs=${failed_jobs}"
cat "${RESULTS}/job-integrity.txt"

echo "# after the load" >> "${RESULTS}/fake-check.txt"
after_fake=1
fake_check "after the load" || after_fake=0

# ---------------------------------------------------------------- summary and verdict
set +e
dc_load run --rm --no-deps -T --entrypoint python locust \
  /app/perf/summarize.py /results "${locust_exit}" "${min_requests}" < /dev/null
summary_exit=$?
set -e

verdict=PASSED
[ "${summary_exit}" = 0 ] || verdict=FAILED
[ "${drained}" = 1 ] || { verdict=FAILED; say "FAIL: queues not drained 2 minutes after the load"; }
[ "${failed_jobs}" = 0 ] || { verdict=FAILED; say "FAIL: ${failed_jobs} failed design runs, compilations or jobs"; }
[ "${after_fake}" = 1 ] || { verdict=FAILED; say "FAIL: fake mode not verified after the load"; }
{
  echo "verdict=${verdict}"
  echo "summary_exit=${summary_exit} locust_exit=${locust_exit} drained=${drained} failed_jobs=${failed_jobs} fake_after=${after_fake}"
} > "${RESULTS}/verdict.txt"
say "${verdict}: ${RESULTS}/summary.md"
[ "${PERF_KEEP:-0}" != 1 ] || say "stack kept (PERF_KEEP=1): Grafana http://127.0.0.1:3002; stop with: bash ${PERF}/run.sh down"
[ "${verdict}" = PASSED ]

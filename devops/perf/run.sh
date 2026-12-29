#!/usr/bin/env bash
# The performance environment (OPS-13): BE-19's load test against a stack sized for load, in fake LLM
# mode, with Prometheus and Grafana. devops/perf/README.md has the baseline and how to compare runs.
#
#   bash devops/perf/run.sh            # full: BE-19 acceptance, 10 users x 300 s, SSE then polling
#   bash devops/perf/run.sh short      # short: a smoke run (CI), 3 users x 120 s, SSE then polling
#   bash devops/perf/run.sh down       # stop a stack kept with PERF_KEEP=1, delete its data volumes
#
# One run: export the pinned backend/ (sources.env), build, start the stack, wait until healthy, CHECK
# FAKE MODE INSIDE THE CONTAINERS (and refuse to run otherwise), run an unmeasured warm-up (PERF_WARMUP,
# default 60 s) in the first mode, then for each mode (SSE, then polling, measured separately): run Locust
# while sampling `docker stats`, wait for the queues to drain, count that mode's failed jobs, check fake
# mode again, save Prometheus query results and the mode's summary.
# Then tear down. Results: devops/perf/results/<time>-<profile>/ (one folder per mode inside).
# Exit 0 only when every mode met every BE-19 target (README.md, "Pass criteria"). Only `full`, unchanged,
# at sources.env's commit, ON A GITHUB RUNNER (.github/workflows/perf.yml) with no other container on the
# host, is the official BE-19 acceptance run. `full` anywhere else runs the same load but is not official.
#
# There is no live mode and no way to ask for one: any other argument is refused.
#
# Settings (optional; any change to the load makes the run's profile "custom": not acceptance):
#   PERF_USERS, PERF_SPAWN_RATE, PERF_RUN_TIME (Locust's --run-time), PERF_MODE (sse | polling: one mode)
#   PERF_WARMUP         seconds of unmeasured warm-up load before the first mode (default 60; 0: none)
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
    -f compose.yaml -f devops/autoscale/compose.autoscale.yaml \
    -f "${PERF}/compose.perf.yaml" -f "${PERF}/compose.perf-autoscale.yaml" \
    --profile api --profile worker --profile autoscale --profile perf "$@"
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
  full) users=10 spawn=1 runtime=300s modes="sse polling" ;;
  short) users=3 spawn=1 runtime=120s modes="sse polling" ;;
  down)
    # The variables compose interpolates must exist; their values don't matter for `down`.
    export JWT_SECRET_KEY=x SESSION_SECRET_KEY=x POSTGRES_PASSWORD=x OPENROUTER_API_KEY='' SKILLFORGE_BACKEND_SRC=x
    teardown
    exit 0
    ;;
  *) die "unknown argument '${PROFILE}': use full, short or down (there is no live mode)" ;;
esac
[ -z "${PERF_MIN_REQUESTS:-}" ] \
  || die "PERF_MIN_REQUESTS is gone: BE-19's targets replaced the 240-request floor (README.md, Pass criteria)"
custom=""
[ -z "${PERF_USERS:-}${PERF_SPAWN_RATE:-}${PERF_RUN_TIME:-}${PERF_MODE:-}${PERF_BACKEND_REF:-}${PERF_WARMUP:-}" ] || custom=1
# The warm-up: the profile's load in the first mode, for this long, measured by nothing (see run_warmup).
warmup_s="${PERF_WARMUP:-60}"
[[ "${warmup_s}" =~ ^[0-9]+$ ]] || die "PERF_WARMUP must be a number of seconds (0: no warm-up)"
users="${PERF_USERS:-${users}}"
spawn="${PERF_SPAWN_RATE:-${spawn}}"
runtime="${PERF_RUN_TIME:-${runtime}}"
modes="${PERF_MODE:-${modes}}"
case "${PERF_MODE:-sse}" in sse | polling) ;; *) die "PERF_MODE must be sse or polling" ;; esac
[[ "${users}" =~ ^[0-9]+$ ]] || die "PERF_USERS must be a number"
[[ "${spawn}" =~ ^[0-9]+([.][0-9]+)?$ ]] || die "PERF_SPAWN_RATE must be a number"
[[ "${runtime}" =~ ^[0-9]+[smh]?$ ]] || die "PERF_RUN_TIME must look like 300s, 5m or 1h"
case "${runtime}" in
  *h) runtime_s=$((${runtime%h} * 3600)) ;;
  *m) runtime_s=$((${runtime%m} * 60)) ;;
  *) runtime_s="${runtime%s}" ;;
esac
label="${PROFILE}"
[ -z "${custom}" ] || label="custom"
# BE-19 acceptance: the full profile exactly as written here, at sources.env's commit.
acceptance=0
[ "${label}" != full ] || acceptance=1
# The official acceptance run is perf.yml's: a fresh GitHub-hosted VM, nothing else on its Docker host.
on_runner=0
[ "${GITHUB_ACTIONS:-}" != true ] || on_runner=1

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
export PERF_UID PERF_GID

{
  echo "run=${run_id}"
  echo "profile=${label} users=${users} spawn_rate=${spawn} run_time=${runtime} modes=${modes// /,} warmup=${warmup_s}s acceptance=${acceptance}"
  echo "devops_commit=$(git rev-parse HEAD)$([ -z "$(git status --porcelain -- compose.yaml devops ai ':!devops/perf/results' ':!devops/perf/.work')" ] || echo ' (with local changes)')"
  echo "backend_ref=${ref}"
  echo "autoscaler=OPS-20, on: worker 1-6, compile-worker 1-5 (compose.perf-autoscale.yaml); each mode starts at 1 of each"
  echo "ai_tree=$(git rev-parse HEAD:ai)"
  echo "runner=$([ "${on_runner}" = 1 ] && echo "GitHub Actions (${RUNNER_OS:-?}, run ${GITHUB_RUN_ID:-?})" || echo "not a GitHub runner: not official")"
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
if ! dc_load --progress plain build migrate model-init autoscaler locust > "${RESULTS}/build.log" 2>&1; then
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
dc up -d api worker compile-worker autoscaler prometheus redis-exporter grafana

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
wait_healthy api worker compile-worker autoscaler prometheus grafana

# ---------------------------------------------------------------- fake mode, or no load
fake_check() {
  local when="$1" service ok=1
  local id
  # Every replica: the autoscaler may have started more workers than the one compose began with.
  for service in api worker compile-worker; do
    for id in $(dc ps -q "${service}"); do
      if ! docker exec -i "${id}" python - "${service}" < "${PERF}/fake_check.py" 2>&1 \
        | tee -a "${RESULTS}/fake-check.txt"; then
        ok=0
      fi
    done
  done
  # The log is read into a variable, never piped into `grep -q`: grep -q stops at the first match,
  # docker compose logs dies of SIGPIPE, and pipefail made that a false "not fake".
  local worker_log
  worker_log="$(dc logs worker 2> /dev/null)" || true  # keeps what was read if logs exits non-zero
  if grep -qF 'LLM mode FAKE' <<< "${worker_log}"; then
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

# ---------------------------------------------------------------- load, one mode at a time
psql() { dc exec -T postgres psql -U skillforge -d skillforge -At -F ' ' -c "$1"; }

# RQ's own timestamps for every job still in Redis, one line each: "<job id> <queue> <enqueued_at>
# <started_at> <ended_at> <status>" ("-" when unset). The database keeps no start time for a design run,
# and RQ deletes a finished job's hash after its result TTL (500 s by default), so run_mode samples this
# during the load and once after it; summarize.py keeps each job's latest line. One EVAL, one round trip.
RQ_JOBS_LUA="local out = {}
for _, k in ipairs(redis.call('KEYS', 'rq:job:*')) do
  if redis.call('TYPE', k)['ok'] == 'hash' then
    local v = redis.call('HMGET', k, 'origin', 'enqueued_at', 'started_at', 'ended_at', 'status')
    for i = 1, 5 do if not v[i] or v[i] == '' then v[i] = '-' end end
    out[#out + 1] = string.sub(k, 8) .. ' ' .. table.concat(v, ' ')
  end
end
return out"
rq_jobs() { dc exec -T redis redis-cli --raw EVAL "${RQ_JOBS_LUA}" 0 2> /dev/null | tr -d '\r' || true; }

sample_stats() {
  local out="$1" ids now tick=0
  echo "time,name,cpu,mem"
  while [ ! -f "${out}/.stop-stats" ]; do
    # Every 4th sample (20 s): RQ's job timestamps, before Redis expires them.
    [ $((tick++ % 4)) != 0 ] || rq_jobs >> "${out}/rq-jobs.txt"
    ids="$(docker ps -q --filter "label=com.docker.compose.project=${PROJECT}")"
    now="$(date -u +%s)"
    # shellcheck disable=SC2086 # one argument per container id
    [ -z "${ids}" ] || docker stats --no-stream --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}}' ${ids} \
      | sed "s/^/${now},/" || true
    sleep 5
  done
}

# Other containers on the same Docker host (another stack, another session) compete for its CPUs, and a
# run next to them is not comparable. Appends who was running, their CPU and the host's load average to
# $1, and keeps the most seen in `others_max`: verdict.txt and summary.md flag any run with others_max > 0.
others_max=0
contention() {
  local file="$1" when="$2" ids n
  ids="$(docker ps --format '{{.ID}} {{.Label "com.docker.compose.project"}}' | awk -v p="${PROJECT}" '$2 != p { print $1 }')"
  n="$(printf '%s' "${ids}" | grep -c . || true)"
  [ "${n}" -le "${others_max}" ] || others_max="${n}"
  {
    echo "## ${when}: $(date -u +%FT%TZ)"
    # /proc/loadavg is not namespaced: inside a container it is the Docker host's (WSL2's VM on Docker Desktop).
    echo "Docker host load average (1, 5, 15 min): $(dc exec -T postgres cat /proc/loadavg 2> /dev/null | cut -d' ' -f1-3) on $(docker info --format '{{.NCPU}}') CPUs"
    echo "other containers running: ${n}"
    # shellcheck disable=SC2086 # one argument per container id
    [ "${n}" = 0 ] || docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' ${ids} || true
  } >> "${file}" 2> /dev/null
}

# Waits up to 2 minutes for every design run, compilation and job to finish and the RQ queue to empty.
wait_drained() {
  local busy queue
  for _ in $(seq 1 40); do
    busy="$(psql "SELECT (SELECT count(*) FROM design_runs WHERE status IN ('queued','running'))
      + (SELECT count(*) FROM compilations WHERE status IN ('pending','running'))
      + (SELECT count(*) FROM jobs WHERE status IN ('queued','running'))" | tr -d '\r')"
    queue="$(dc exec -T redis redis-cli LLEN rq:queue:skills | tr -d '\r')"
    if [ "${busy}" = 0 ] && [ "${queue}" = 0 ]; then
      return 0
    fi
    sleep 3
  done
  return 1
}

# The warm-up: the profile's users, in the first mode, for warmup_s seconds before anything is measured,
# so the first mode doesn't pay for a cold stack: first requests, connection pools, the autoscaler's
# first scale-up. On 13 Dec, without it, SSE (always first) averaged 18.6 s end to end in its first 30 s
# against 11.7 s after. None of it is counted. Its Locust output goes to warmup/ and is never summarized;
# the queues drain before the first mode; each mode counts only the jobs created after it starts, starts
# again from 1 worker of each kind, and has its own Prometheus window. Its outcome is recorded, never
# judged: a stack that can't take load fails the measured modes anyway.
warmup_note="none (PERF_WARMUP=0)"
run_warmup() {
  local mode="${modes%% *}" out="${RESULTS}/warmup" warm_exit warm_drained
  mkdir -p "${out}"
  export PERF_RESULTS_DIR="./${out}" PERF_MODE="${mode}"
  say "warm-up (${mode}, not measured): ${users} users, spawn rate ${spawn}/s, ${warmup_s}s"
  set +e
  dc_load run --rm --no-deps -T locust \
    -f /app/backend/performance/locustfile.py,/app/perf/perf_listener.py \
    --headless --host http://127.0.0.1:8019 \
    --users "${users}" --spawn-rate "${spawn}" --run-time "${warmup_s}s" --stop-timeout 150 \
    --exit-code-on-error 0 --logfile /results/locust.log --only-summary < /dev/null > "${out}/locust.out" 2>&1
  warm_exit=$?
  set -e
  if wait_drained; then warm_drained=yes; else warm_drained=no; fi
  warmup_note="${warmup_s} s, ${users} users, ${mode} mode; excluded from every metric (Locust exit ${warm_exit}, queues drained after it: ${warm_drained})"
  say "warm-up done: Locust exit ${warm_exit}, drained ${warm_drained}"
}

# Runs one mode's load and its checks; sets mode_verdict and appends that mode's line to `verdicts`.
verdicts=""
after_fake=1
run_mode() {
  local mode="$1" out="${RESULTS}/$1" since log_from sampler locust_exit drained failed_jobs summary_exit
  mkdir -p "${out}"
  # Locust's /results is this mode's folder; SKILLFORGE_LOAD_MODE comes from PERF_MODE.
  export PERF_RESULTS_DIR="./${out}" PERF_MODE="${mode}"
  # This mode's jobs are the ones created from here on (the database's clock, not the host's).
  since="$(psql "SELECT now()" | tr -d '\r')"
  # Each mode starts from idle, as OPS-20's target does: 1 worker of each kind (the queues drained
  # after the previous mode, so these replicas are idle). The autoscaler takes it from there.
  dc up -d --no-deps --no-recreate --no-build --scale worker=1 --scale compile-worker=1 \
    worker compile-worker > /dev/null 2>&1
  # Where this mode's part of the autoscaler's decision log starts.
  log_from="$(dc logs --no-log-prefix autoscaler 2> /dev/null | wc -l)"

  contention "${out}/contention.txt" "before the ${mode} load"
  sample_stats "${out}" > "${out}/docker-stats.csv" 2> /dev/null &
  sampler=$!
  say "load (${mode}): ${users} users, spawn rate ${spawn}/s, ${runtime} (Grafana: http://127.0.0.1:3002)"
  set +e
  # --exit-code-on-error 0: failed requests are judged by the error-rate target in summarize.py, not by
  # Locust's any-failure exit code. Locust still exits non-zero on its own errors and when the
  # locustfile refuses to start (BE-19's safety preflight sets the exit code), and that fails the mode.
  dc_load run --rm --no-deps -T locust \
    -f /app/backend/performance/locustfile.py,/app/perf/perf_listener.py \
    --headless --host http://127.0.0.1:8019 \
    --users "${users}" --spawn-rate "${spawn}" --run-time "${runtime}" --stop-timeout 150 \
    --exit-code-on-error 0 \
    --csv /results/locust --csv-full-history --html /results/locust.html \
    --logfile /results/locust.log --only-summary < /dev/null
  locust_exit=$?
  set -e
  touch "${out}/.stop-stats"
  wait "${sampler}" || true
  rm -f "${out}/.stop-stats"
  contention "${out}/contention.txt" "after the ${mode} load"
  say "Locust (${mode}) exited ${locust_exit}"

  # After the load: drained, and this mode's jobs intact.
  drained=0
  if wait_drained; then drained=1; fi
  psql "SELECT 'design_runs', status, count(*) FROM design_runs WHERE created_at >= '${since}' GROUP BY status
    UNION ALL SELECT 'compilations', status, count(*) FROM compilations WHERE created_at >= '${since}' GROUP BY status
    UNION ALL SELECT 'jobs', status, count(*) FROM jobs WHERE created_at >= '${since}' GROUP BY status
    ORDER BY 1, 2" | tr -d '\r' > "${out}/job-integrity.txt"
  failed_jobs="$(awk '$2 == "failed" { n += $3 } END { print n + 0 }' "${out}/job-integrity.txt")"
  # The server's side of the per-phase breakdown (summarize.py joins it with Locust's timelines): each
  # design run's RQ job and completion, each compilation's job rows. Epoch seconds, "-" when unset.
  rq_jobs >> "${out}/rq-jobs.txt"
  psql "SELECT id, coalesce(queue_job_id, '-'), extract(epoch FROM created_at),
      coalesce(extract(epoch FROM completed_at)::text, '-'), status
    FROM design_runs WHERE created_at >= '${since}'" | tr -d '\r' > "${out}/design-runs.txt"
  psql "SELECT c.id, extract(epoch FROM c.created_at), coalesce(extract(epoch FROM c.completed_at)::text, '-'),
      c.status, count(j.id), coalesce(extract(epoch FROM min(j.created_at))::text, '-'),
      coalesce(extract(epoch FROM min(j.started_at))::text, '-'),
      coalesce(extract(epoch FROM max(j.completed_at))::text, '-'), coalesce(max(j.attempts), 0)
    FROM compilations c LEFT JOIN jobs j ON j.compilation_id = c.id
    WHERE c.created_at >= '${since}' GROUP BY c.id" | tr -d '\r' > "${out}/compilations.txt"
  say "after the ${mode} load: drained=${drained}, failed design runs/compilations/jobs=${failed_jobs}"
  cat "${out}/job-integrity.txt"

  echo "# after the ${mode} load" >> "${RESULTS}/fake-check.txt"
  fake_check "after the ${mode} load" || after_fake=0
  # This mode's autoscaler decisions (JSON lines): summarize.py reports the replicas they reached.
  dc logs --no-log-prefix autoscaler 2> /dev/null | tail -n "+$((log_from + 1))" > "${out}/autoscaler.log" || true

  # The mode's summary and verdict: every BE-19 target, in summarize.py.
  if [ -f "${out}/run.json" ]; then
    set +e
    dc_load run --rm --no-deps -T --entrypoint python locust \
      /app/perf/summarize.py /results "${locust_exit}" "${users}" "${runtime_s}" "${acceptance}" \
      "${failed_jobs}" "${drained}" < /dev/null
    summary_exit=$?
    set -e
  else
    say "FAIL (${mode}): Locust wrote no run.json (${out}/locust.log)"
    printf '## %s: FAILED\n\nLocust wrote no run.json: see locust.log.\n' "${mode}" > "${out}/summary.md"
    summary_exit=1
  fi
  mode_verdict=PASSED
  [ "${summary_exit}" = 0 ] || mode_verdict=FAILED
  say "${mode}: ${mode_verdict}"
  verdicts+="${mode}: verdict=${mode_verdict} summary_exit=${summary_exit} locust_exit=${locust_exit} drained=${drained} failed_jobs=${failed_jobs}"$'\n'
}

[ "${warmup_s}" = 0 ] || run_warmup
verdict=PASSED
for mode in ${modes}; do
  run_mode "${mode}"
  [ "${mode_verdict}" = PASSED ] || verdict=FAILED
done
[ "${after_fake}" = 1 ] || { verdict=FAILED; say "FAIL: fake mode not verified after the load"; }

# ---------------------------------------------------------------- overall verdict
shared="no other containers on the Docker host"
if [ "${others_max}" != 0 ]; then
  shared="${others_max} other containers on the Docker host (<mode>/contention.txt): not official, rerun alone"
  say "WARNING: ${shared}"
fi
official=0
if [ "${acceptance}" != 1 ]; then
  kind="not BE-19 acceptance: profile ${label}"
elif [ "${on_runner}" != 1 ]; then
  kind="BE-19's load, not official: only perf.yml on a GitHub runner is"
elif [ "${others_max}" != 0 ]; then
  kind="BE-19's load, not official: other containers on the host"
else
  official=1
  kind="official BE-19 acceptance run (GitHub runner)"
fi
{
  echo "verdict=${verdict}"
  echo "acceptance=${acceptance} official=${official} (${kind})"
  printf '%s' "${verdicts}"
  echo "fake_after=${after_fake}"
  echo "warmup=${warmup_note}"
  echo "other_containers_max=${others_max} (${shared})"
} > "${RESULTS}/verdict.txt"
{
  echo "# Perf run: ${verdict} (${kind})"
  echo
  echo "Profile ${label}: ${users} users, spawn rate ${spawn}/s, ${runtime} per mode; modes: ${modes}."
  echo "Fake AI only: these numbers measure the platform, not a model. Fake mode after the load: $([ "${after_fake}" = 1 ] && echo verified || echo '**NOT verified**')."
  echo
  echo "Host: ${shared}."
  echo
  echo "Warm-up before the first mode: ${warmup_note}."
  # Both modes ran: where SSE and polling differ, phase by phase (summarize.py --compare).
  if [ -f "${RESULTS}/sse/summary.json" ] && [ -f "${RESULTS}/polling/summary.json" ]; then
    echo
    PERF_RESULTS_DIR="./${RESULTS}" dc_load run --rm --no-deps -T --entrypoint python locust \
      /app/perf/summarize.py --compare /results < /dev/null 2> /dev/null \
      || echo "(the SSE vs polling comparison could not be written)"
  fi
  for mode in ${modes}; do
    echo
    cat "${RESULTS}/${mode}/summary.md" 2> /dev/null || printf '## %s: no summary\n' "${mode}"
  done
} > "${RESULTS}/summary.md"
say "${verdict} (${kind}): ${RESULTS}/summary.md"
[ "${PERF_KEEP:-0}" != 1 ] || say "stack kept (PERF_KEEP=1): Grafana http://127.0.0.1:3002; stop with: bash ${PERF}/run.sh down"
[ "${verdict}" = PASSED ]

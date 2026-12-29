#!/usr/bin/env bash
# Worker autoscaling (OPS-20): start the stack with the autoscaler, and prove it with a load test in fake LLM
# mode. Guide and evidence: devops/autoscale/README.md. Docker + Bash (Git Bash on Windows).
#
#   bash devops/autoscale/autoscale.sh up         # build; start api, workers, autoscaler and Prometheus
#   bash devops/autoscale/autoscale.sh prove      # the load test, autoscaling on: exit 0 only if the target is met
#   bash devops/autoscale/autoscale.sh baseline   # the same t=0 spike with autoscaling OFF (1 worker), to compare
#   bash devops/autoscale/autoscale.sh status     # services, replicas, the autoscaler's last decisions
#   bash devops/autoscale/autoscale.sh logs       # the autoscaler's decision log (JSON lines)
#   bash devops/autoscale/autoscale.sh down       # stop and remove the containers (volumes kept)
#
# Always fake LLM mode: there is no live option, and the script refuses OPENROUTER_API_KEY or a real pipeline.
# Settings, all optional, from your shell:
#   COMPOSE_PROJECT_NAME   the stack to use (default: compose.yaml's `skillforge`); the evidence used `ops20`
#   SKILLFORGE_IMAGE_TAG   image tag (default local); use your own (e.g. ops20) to leave other stacks' images alone
#   RUN_NAME               evidence folder name for prove/baseline (default: prove / baseline)
#   POSTGRES_PORT, REDIS_PORT, API_PORT, PROMETHEUS_PORT   host ports, when the defaults are taken
#   AUTOSCALE_WORKER_MIN/MAX, AUTOSCALE_COMPILE_MIN/MAX    replica limits (default 1-6 and 1-5)
#   SKILLFORGE_BACKEND_SRC backend/ to build (default: ./backend, else the pinned export in .demo/src/backend)
set -euo pipefail
export MSYS_NO_PATHCONV=1 # Git Bash on Windows: keep /paths as they are for docker

ROOT="$(git rev-parse --show-toplevel)"
cd "${ROOT}"

say() { printf 'autoscale: %s\n' "$*"; }
die() { printf 'autoscale: ERROR: %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- fake mode, always
if [ -n "${OPENROUTER_API_KEY:-}" ]; then
  die "OPENROUTER_API_KEY is set: this script runs fake mode only (unset it, or use an empty value)"
fi
case "${SKILLFORGE_PIPELINE:-fake}" in fake) ;; *) die "SKILLFORGE_PIPELINE must be fake here" ;; esac
export SKILLFORGE_PIPELINE=fake SKILLFORGE_LLM_BACKEND=fake OPENROUTER_API_KEY=
# The monitoring overlay is in the file list for Prometheus only; Alertmanager is never started, but compose
# wants its secrets' variables set.
export ONCALL_TELEGRAM_BOT_TOKEN="${ONCALL_TELEGRAM_BOT_TOKEN-}" ONCALL_TELEGRAM_CHAT_ID="${ONCALL_TELEGRAM_CHAT_ID-}"

[ -f .env ] || { cp .env.example .env; say "created .env from .env.example (local placeholders)"; }

if [ -z "${SKILLFORGE_BACKEND_SRC:-}" ]; then
  if [ -f backend/app/main.py ]; then
    export SKILLFORGE_BACKEND_SRC=./backend
  else
    export SKILLFORGE_BACKEND_SRC=./.demo/src/backend
  fi
fi

FILES=(-f compose.yaml -f devops/autoscale/compose.autoscale.yaml -f devops/monitoring/compose.monitoring.yaml)
PROFILES=(--profile api --profile worker --profile autoscale)
dc() { docker compose "${FILES[@]}" "${PROFILES[@]}" "$@"; }

backend_sources() {
  [ -f "${SKILLFORGE_BACKEND_SRC}/app/main.py" ] && return
  say "backend/ is not checked out: exporting the pinned commit (devops/release/sources.env)"
  local pins
  pins="$(bash devops/release/sources.sh)"
  while IFS= read -r line; do export "${line?}"; done <<< "${pins}"
  bash devops/demo/fetch-sources.sh
}

up() {
  backend_sources
  if [ "${AUTOSCALE_NO_BUILD:-0}" != 1 ]; then
    say "building the api, worker and autoscaler images (tag ${SKILLFORGE_IMAGE_TAG:-local})"
    dc build migrate model-init autoscaler
  fi
  say "starting postgres, redis, api, the workers and the autoscaler (fake LLM mode)"
  dc up -d --no-build --wait --wait-timeout 600
  say "starting Prometheus (only it, from the monitoring overlay)"
  dc --profile monitoring up -d --no-deps --wait prometheus
  status
}

status() {
  dc ps --format 'table {{.Service}}\t{{.Name}}\t{{.Status}}'
  say "the autoscaler's last decisions:"
  dc logs --no-log-prefix --tail 400 autoscaler 2> /dev/null | grep -E '"event": "(scaled|config_check|scale_error|start)"' \
    | tail -8 || true
}

# A new account for each load test, signed in through devops/demo/seed.py token in the api container (as
# devops/compose/integration-check.sh does): Backend keeps projects to their owner, so loadgen.py sends the token
# on every API call. The password reaches seed.py through the environment (-e NAME), the token reaches loadgen.py
# on its stdin: neither is on a command line or in a container's environment.
load_token() {
  (
    SEED_DEMO_EMAIL="ops20-load-$(date +%s)-$$@example.com"
    SEED_DEMO_PASSWORD="ops20-$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
    export SEED_DEMO_EMAIL SEED_DEMO_PASSWORD
    dc exec -T -e SEED_DEMO_EMAIL -e SEED_DEMO_PASSWORD api python - token < devops/demo/seed.py | tr -d '\r'
  )
}

load() {
  local scenario="$1" name="$2"
  local out="devops/autoscale/evidence/${name}"
  rm -rf "${out}"
  mkdir -p "${out}"
  chmod 0777 "${out}" # the load test runs as uid 10001 and writes here
  local token
  token="$(load_token)" || die "could not sign in (devops/demo/seed.py token in the api container)"
  [ -n "${token}" ] || die "devops/demo/seed.py token printed no token"
  say "load test '${scenario}' -> ${out}/ (several minutes; progress below)"
  local rc=0
  printf '%s\n' "${token}" | LOAD_OUT_DIR="./${out}" LOAD_SCENARIO="${scenario}" \
    dc --profile autoscale-load run --rm --no-deps -T autoscale-load || rc=$?
  unset token
  dc logs --no-log-prefix --since 60m autoscaler > "${out}/autoscaler.log" 2>&1 || true
  [ -f "${out}/summary.json" ] || die "the load test wrote no summary (exit ${rc})"
  say "summary: ${out}/summary.json, graph: ${out}/autoscale.svg, decisions: ${out}/autoscaler.log"
  return "${rc}"
}

set_autoscaling() {
  local enabled="$1"
  say "autoscaler: AUTOSCALE_ENABLED=${enabled}"
  AUTOSCALE_ENABLED="${enabled}" dc up -d --no-deps --no-build --wait autoscaler
}

command="${1:-}"
case "${command}" in
  up) up ;;
  prove)
    set_autoscaling true
    load full "${RUN_NAME:-prove}"
    ;;
  baseline)
    # Autoscaling off, one worker: the t=0 spike alone (4 x 60 s simulated design runs + 2 real ones).
    set_autoscaling false
    dc up -d --no-deps --no-recreate --no-build --scale worker=1 --scale compile-worker=1 worker compile-worker
    rc=0
    load spike "${RUN_NAME:-baseline}" || rc=$?
    set_autoscaling true
    exit "${rc}"
    ;;
  status) status ;;
  logs) dc logs --no-log-prefix --tail "${TAIL:-200}" autoscaler ;;
  down) dc --profile monitoring --profile autoscale-load down --remove-orphans ;;
  -h | --help | help | "") sed -n '2,20p' "$0" ;;
  *) die "unknown command '${command}' (up, prove, baseline, status, logs, down)" ;;
esac

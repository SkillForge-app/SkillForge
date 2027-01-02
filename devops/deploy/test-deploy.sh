#!/usr/bin/env bash
# Tests devops/deploy/deploy.sh on a throwaway compose project (OPS-07): a scratch git repository holds a toy stack
# with the same shape as SkillForge's (postgres; a one-shot `migrate` that must exit 0; an HTTP app with a health
# check that waits for migrate; skillforge-* images built per version), and annotated tags v0.0.1 to v0.0.6. The
# deploy script from THIS checkout deploys them into a scratch deploy folder, as it would on a host. Checks:
#   - a missing production.env value, an APP_ENV that is not exactly staging or production (in production.env, or
#     in the shell, which compose lets win), a bad tag, an unknown tag, a lightweight tag and a held lock are
#     refused, with nothing changed;
#   - deploy, then upgrade: current and previous recorded, a pg_dump before the migrations, the data kept;
#   - an unhealthy container, a failed migration and a failed HTTP check each roll back to the running tag,
#     with exit 2, and the old version serves again;
#   - `deploy.sh rollback` starts the previous tag without its migrations;
#   - the script run as the workflow runs it (`bash -s -- <tag>` on stdin);
#   - old releases pruned (checkouts and images), only current and previous kept;
#   - images pulled from a registry (SKILLFORGE_DEPLOY_REGISTRY), with a local registry container (Linux only:
#     Docker Desktop's daemon can't reach it, so it is skipped there);
#   - SkillForge's compose.yaml renders with the production overlay, with the expected services (no containers);
#   - in real LLM mode, the OpenRouter key goes to exactly the services that call models (api and worker), as a
#     compose secret, and to no service's environment (rc.3's staging: the api had none, 503 MissingApiKey);
#   - the services that embed (api and worker) mount the model volume read-only, offline, after model-init (the
#     demo: the api had no model, so the gap check answered 503);
#   - deploy.sh prints the host's memory and swap, and warns when a small host has no swap;
#   - in real pipeline mode, the starter knowledge base is loaded when empty (once: --if-empty) and the worker's
#     knowledge check gates the deploy: a release whose seed leaves it empty rolls back (exit 2); fake mode and a
#     release from before the step skip it. A fake `python` in the toy image plays the seed and the check.
#
#   bash devops/deploy/test-deploy.sh            # about 3 minutes; Docker must be running
#   KEEP=1 bash devops/deploy/test-deploy.sh     # leave the project, images and folders to look at
#
# Pulls busybox, the pgvector image compose.yaml pins, and registry if they are missing. Everything it makes is
# named after a random project (sfdeploytest<N>) and removed at the end, also when it fails.
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
DEPLOY="${ROOT}/devops/deploy/deploy.sh"
BUSYBOX='busybox@sha256:a46257e06c82ad85242d0d38077d0a52d9896389ca60a1a59d3463db586e5fa4'
POSTGRES='pgvector/pgvector:0.8.6-pg18@sha256:2ba9ca5f2e7daa0f0e7723cba1ee9167bab54efd3640516a44ac1a928dd67e7a'
# registry 3.1.4 (distribution), the digest docker pull registry:3 gave on 13 Dec 2026.
REGISTRY_IMAGE='registry:3@sha256:478f5cb50b0be69cec368703677c25cfc92f69b47dc35ad0d79f797f461f00d2'

P="sfdeploytest${RANDOM}"
WORK="$(mktemp -d)"
ORIGIN="${WORK}/origin.git"
SRC="${WORK}/src"
export SKILLFORGE_DEPLOY_DIR="${WORK}/deploy"
export SKILLFORGE_DEPLOY_PROJECT="${P}"
export SKILLFORGE_DEPLOY_CHECKS="app:8080/"
export SKILLFORGE_DEPLOY_TIMEOUT=30
unset SKILLFORGE_DEPLOY_REGISTRY SKILLFORGE_DEPLOY_SKIP_BACKUP
FAILS=0
STEP=0

say() { printf 'test-deploy: %s\n' "$*"; }
ok() { say "ok   $*"; }
bad() { say "FAIL $*"; FAILS=$((FAILS + 1)); }

cleanup() {
  local code=$?
  if [ "${KEEP:-0}" = 1 ]; then
    say "KEEP=1: left project ${P}, images skillforge-${P}:*, ${WORK}"
    return
  fi
  docker compose -p "${P}" down --volumes --remove-orphans --timeout 2 > /dev/null 2>&1 || true
  docker rm -f "${P}-registry" > /dev/null 2>&1 || true
  docker image ls --format '{{.Repository}}:{{.Tag}}' | tr -d '\r' \
    | grep -E "^(127\.0\.0\.1:[0-9]+/)?skillforge-${P}:" | while IFS= read -r img; do
      docker image rm -f "${img}" > /dev/null 2>&1 || true
    done
  rm -rf "${WORK}"
  exit "${code}"
}
trap cleanup EXIT

# ---------------------------------------------------------------- the toy repository

mkdir -p "${SRC}/app/www" "${SRC}/app/flags" "${SRC}/app/bin" "${SRC}/devops/deploy"
git init --quiet --bare -b main "${ORIGIN}"
git -C "${SRC}" init --quiet -b main
git -C "${SRC}" config core.autocrlf false
git -C "${SRC}" config user.email deploy-test@example.invalid
git -C "${SRC}" config user.name deploy-test
git -C "${SRC}" remote add origin "${ORIGIN}"

cat > "${SRC}/compose.yaml" << EOF
# The toy stack: SkillForge's shape (compose.yaml), much smaller.
name: toy
services:
  postgres:
    image: ${POSTGRES}
    environment:
      POSTGRES_USER: skillforge
      POSTGRES_DB: skillforge
      POSTGRES_PASSWORD: \${POSTGRES_PASSWORD:?}
    volumes:
      - pgdata:/var/lib/postgresql
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U skillforge -d skillforge"]
      interval: 2s
      timeout: 5s
      retries: 30
  migrate:
    profiles: [api]
    build: ./app
    image: skillforge-${P}:\${SKILLFORGE_IMAGE_TAG:-local}
    # Records which release migrated, in the data volume; fails when the release says so.
    command: ["sh", "-c", "cat /www/version >> /data/migrations && test ! -f /flags/fail-migrate"]
    volumes:
      - data:/data
    depends_on:
      postgres:
        condition: service_healthy
    restart: "no"
  app:
    profiles: [api]
    image: skillforge-${P}:\${SKILLFORGE_IMAGE_TAG:-local}
    pull_policy: never
    command: ["httpd", "-f", "-p", "8080", "-h", "/www"]
    ports:
      - "127.0.0.1::8080"
    volumes:
      - data:/data:ro
    healthcheck:
      test: ["CMD", "sh", "-c", "test ! -f /flags/unhealthy"]
      interval: 1s
      timeout: 2s
      retries: 2
    depends_on:
      migrate:
        condition: service_completed_successfully
  # The toy worker: deploy.sh's knowledge step runs its seed in a one-off of this service and its check in it.
  worker:
    profiles: [api]
    image: skillforge-${P}:\${SKILLFORGE_IMAGE_TAG:-local}
    pull_policy: never
    command: ["sleep", "2147483647"]
    volumes:
      - data:/data
    depends_on:
      migrate:
        condition: service_completed_successfully
volumes:
  pgdata:
  data:
EOF
cat > "${SRC}/devops/deploy/compose.production.yaml" << 'EOF'
services:
  migrate:
    profiles: [production]
  app:
    profiles: [production]
  worker:
    profiles: [production]
EOF
printf 'POSTGRES_PASSWORD=\n' > "${SRC}/devops/deploy/production.env.example"
printf 'FROM %s\nCOPY www /www\nCOPY flags /flags\nCOPY --chmod=0755 bin/python /bin/python\n' "${BUSYBOX}" \
  > "${SRC}/app/Dockerfile"
touch "${SRC}/app/flags/.keep"
# No line-end conversion in any checkout (a Windows clone with core.autocrlf=true would give the script a CRLF
# shebang, which the container can't run).
printf '* -text\n' > "${SRC}/.gitattributes"
# The toy's python: the two commands of deploy.sh's knowledge step, with the knowledge base as /data/knowledge.
cat > "${SRC}/app/bin/python" << 'EOF'
#!/bin/sh
echo "python $*" >> /data/python-calls
case "$*" in
  "-m skillforge_data.seed_knowledge --apply --if-empty")
    if [ -s /data/knowledge ]; then echo "toy seed: skip, the knowledge base has chunks"; exit 0; fi
    [ -f /seed/data/skillforge_data/seed_knowledge.py ] || { echo "toy seed: no data/ mounted"; exit 1; }
    [ "$(pwd)" = /seed/data ] || { echo "toy seed: not run from data/"; exit 1; }
    if [ -f /flags/seed-writes-nothing ]; then echo "toy seed: wrote nothing"; exit 0; fi
    echo 71 > /data/knowledge
    echo "toy seed: 71 chunks"
    ;;
  "/app/devops/worker_check.py --require-knowledge")
    if [ -s /data/knowledge ]; then echo "worker: knowledge ok ($(cat /data/knowledge) chunks)"; exit 0; fi
    echo "worker: knowledge base EMPTY"
    exit 1
    ;;
  *) echo "toy python: unexpected arguments: $*"; exit 2 ;;
esac
EOF

# release <tag> <content> [flag]: one commit and its annotated tag. The flag (unhealthy, fail-migrate, no-index,
# seed-writes-nothing)
# breaks that release; the next release is clean again.
release() {
  local tag="$1" content="$2" flag="${3:-}"
  rm -f "${SRC}/app/flags/unhealthy" "${SRC}/app/flags/fail-migrate" "${SRC}/app/flags/seed-writes-nothing"
  printf '%s\n' "${content}" > "${SRC}/app/www/version"
  if [ "${flag}" = no-index ]; then
    rm -f "${SRC}/app/www/index.html"
  else
    printf '%s\n' "${content}" > "${SRC}/app/www/index.html"
    [ -z "${flag}" ] || touch "${SRC}/app/flags/${flag}"
  fi
  git -C "${SRC}" add -A
  git -C "${SRC}" commit --quiet -m "${tag}"
  git -C "${SRC}" tag -a "${tag}" -m "${tag}"
}
release v0.0.1 one
release v0.0.2 two
release v0.0.3 three unhealthy
release v0.0.4 four fail-migrate
release v0.0.5 five no-index
release v0.0.6 six
git -C "${SRC}" tag v0.0.7  # lightweight: refused
git -C "${SRC}" push --quiet origin main --tags

mkdir -p "${SKILLFORGE_DEPLOY_DIR}"
git clone --quiet "${ORIGIN}" "${SKILLFORGE_DEPLOY_DIR}/repo"
ENV_FILE="${SKILLFORGE_DEPLOY_DIR}/production.env"
printf 'POSTGRES_PASSWORD=\n' > "${ENV_FILE}"
chmod 600 "${ENV_FILE}"

# ---------------------------------------------------------------- helpers

# deploy <expected exit> <args...>: runs deploy.sh; its output goes to a file, shown when the exit is wrong.
deploy() {
  local want="$1" code=0 out
  shift
  STEP=$((STEP + 1))
  out="${WORK}/step${STEP}.log"
  bash "${DEPLOY}" "$@" > "${out}" 2>&1 || code=$?
  if [ "${code}" = "${want}" ]; then
    ok "deploy.sh $* -> exit ${code}"
  else
    bad "deploy.sh $* -> exit ${code}, expected ${want}; its output:"
    sed 's/^/    | /' "${out}"
  fi
  LAST="${out}"
}

state() { tr -d '\r\n' 2> /dev/null < "${SKILLFORGE_DEPLOY_DIR}/state/$1" || true; }

expect_state() {
  local current previous
  current="$(state current)"
  previous="$(state previous)"
  if [ "${current}" = "$1" ] && [ "${previous}" = "$2" ]; then
    ok "recorded: current ${current:-none}, previous ${previous:-none}"
  else
    bad "recorded: current '${current}', previous '${previous}'; expected '$1', '$2'"
  fi
}

# The project's running app container.
app() {
  docker ps --filter "label=com.docker.compose.project=${P}" --filter "label=com.docker.compose.service=app" \
    --format '{{.ID}}' | tr -d '\r' | head -n 1
}

# The running app: what it serves and its image.
expect_serving() {
  local id addr body image
  id="$(app)"
  addr="$(docker port "${id}" 8080/tcp 2> /dev/null | tr -d '\r' | head -n 1 || true)"
  addr="127.0.0.1:${addr##*:}"
  body="$(curl -fsS --max-time 5 "http://${addr}/" 2> /dev/null | tr -d '\r' || true)"
  image="$(docker inspect --format '{{.Config.Image}}' "${id}" 2> /dev/null | tr -d '\r' || true)"
  if [ "${body}" = "$1" ] && [ "${image}" = "skillforge-${P}:$2" ]; then
    ok "app serves '${body}' from ${image}"
  else
    bad "app serves '${body}' from '${image}'; expected '$1' from skillforge-${P}:$2"
  fi
}

# The releases that migrated, in order (the migrate service appends to the data volume).
migrations() {
  MSYS_NO_PATHCONV=1 docker exec "$(app)" cat /data/migrations 2> /dev/null | tr -d '\r' | paste -sd ' ' - || true
}

expect_migrations() {
  local got
  got="$(migrations)"
  if [ "${got}" = "$1" ]; then ok "migrations: ${got}"; else bad "migrations: '${got}', expected '$1'"; fi
}

expect_log() {
  if grep -qF -- "$1" "${LAST}"; then ok "output says: $1"; else bad "output does not say: $1"; fi
}

# ---------------------------------------------------------------- the checks

say "project ${P}, work folder ${WORK}"

# SkillForge's own files: compose.yaml with the production overlay (and monitoring's file, as deploy.sh lists it)
# renders with production.env.example's names filled in, and the production profile turns on exactly these
# services. No container.
sed -E 's/^([A-Z][A-Z0-9_]*)=$/\1=placeholder/' "${ROOT}/devops/deploy/production.env.example" > "${WORK}/real.env"
root="${ROOT}"
if command -v cygpath > /dev/null 2>&1; then root="$(cygpath -m "${ROOT}")"; fi
got="$(cd "${ROOT}" && DEPLOY_ROOT="${root}" OPENROUTER_API_KEY='' ONCALL_TELEGRAM_BOT_TOKEN='' ONCALL_TELEGRAM_CHAT_ID='' \
  docker compose -p "${P}" --env-file "${WORK}/real.env" -f compose.yaml -f devops/deploy/compose.production.yaml \
  -f devops/monitoring/compose.monitoring.yaml --profile production config --services | tr -d '\r' | sort | paste -sd ' ' -)"
want="api compile-worker migrate model-init objectstore objectstore-init postgres redis web worker"
if [ "${got}" = "${want}" ]; then ok "production profile: ${got}"; else bad "production profile: '${got}', expected '${want}'"; fi

# Real LLM mode, as a real-mode deploy renders it: the key line in production.env. The services that call models
# (api: the request's analysis and safety screening, the spec screening; worker: the design runs) get the key as
# the compose secret openrouter_api_key, and only those; no service has it in its environment. compile-worker
# makes no model calls. A dummy value: nothing starts.
{ grep -v -E '^(SKILLFORGE_PIPELINE|SKILLFORGE_LLM_BACKEND|OPENROUTER_API_KEY)=' "${WORK}/real.env"
  printf 'SKILLFORGE_PIPELINE=real\nSKILLFORGE_LLM_BACKEND=litellm\nOPENROUTER_API_KEY=test-deploy-dummy\n'; } > "${WORK}/real-llm.env"
rendered="$(cd "${ROOT}" && DEPLOY_ROOT="${root}" ONCALL_TELEGRAM_BOT_TOKEN='' ONCALL_TELEGRAM_CHAT_ID='' \
  docker compose -p "${P}" --env-file "${WORK}/real-llm.env" -f compose.yaml -f devops/deploy/compose.production.yaml \
  -f devops/monitoring/compose.monitoring.yaml --profile production config --format json)"
got="$(printf '%s' "${rendered}" | python3 -c '
import json, sys
services = json.load(sys.stdin)["services"]
print(" ".join(sorted(n for n, s in services.items() if any(x.get("source") == "openrouter_api_key" for x in s.get("secrets") or []))))')"
if [ "${got}" = "api worker" ]; then ok "real LLM mode: the key secret goes to ${got}"; else bad "real LLM mode: the key secret goes to '${got}', expected 'api worker'"; fi
in_env="$(printf '%s' "${rendered}" | python3 -c '
import json, sys
services = json.load(sys.stdin)["services"]
print(" ".join(sorted(n for n, s in services.items() if "OPENROUTER_API_KEY" in (s.get("environment") or {}))))')"
if [ -z "${in_env}" ]; then ok "real LLM mode: no service has the key in its environment"; else bad "the key is in the environment of: ${in_env}"; fi
# The services that embed in real LLM mode (api: the registry gap check, search and publishing, in the request;
# worker: retrieval and the design runs) read the pinned model from the `models` volume: read-only, offline, and
# only after model-init. The demo's bug: the api had no model, so GET /design-runs/{id}/gap-check answered 503.
got="$(printf '%s' "${rendered}" | python3 -c '
import json, sys
services = json.load(sys.stdin)["services"]
def reads_model(s):
    mounts = [v for v in s.get("volumes") or [] if v.get("target") == "/models"]
    after = (s.get("depends_on") or {}).get("model-init") or {}
    return (
        len(mounts) == 1 and mounts[0].get("source") == "models" and mounts[0].get("read_only") is True
        and (s.get("environment") or {}).get("HF_HUB_OFFLINE") == "1"
        and after.get("condition") == "service_completed_successfully"
    )
print(" ".join(sorted(n for n, s in services.items() if reads_model(s))))')"
if [ "${got}" = "api worker" ]; then
  ok "real LLM mode: the model volume, read-only and offline, after model-init: ${got}"
else
  bad "real LLM mode: the services that read the model as the api and worker must: '${got}', expected 'api worker'"
fi

deploy 1 v0.0.1
expect_log "needs a value for: POSTGRES_PASSWORD"
expect_state "" ""
printf 'POSTGRES_PASSWORD=toy-%s\n' "${RANDOM}" > "${ENV_FILE}"

# APP_ENV: exactly staging or production, or nothing is deployed.
deploy 1 v0.0.1
expect_log "APP_ENV must be exactly staging or production"
for value in development Production "production " "'staging"; do
  printf 'POSTGRES_PASSWORD=toy-%s\nAPP_ENV=%s\n' "${RANDOM}" "${value}" > "${ENV_FILE}"
  deploy 1 v0.0.1
  expect_log "APP_ENV must be exactly staging or production"
done
if grep -qF "'staging" "${LAST}"; then bad "the refusal printed APP_ENV's value"; else ok "the refusal does not print the value"; fi
printf 'POSTGRES_PASSWORD=toy-%s\nAPP_ENV=production\n' "${RANDOM}" > "${ENV_FILE}"
export APP_ENV=development # the shell wins over production.env in compose, so it is checked too
deploy 1 v0.0.1
expect_log "this shell's APP_ENV"
unset APP_ENV
expect_state "" ""
# The last APP_ENV line counts, with the quotes compose removes: the deploys below run as production.
printf "POSTGRES_PASSWORD=toy-%s\nAPP_ENV=development\nAPP_ENV='production'\n" "${RANDOM}" > "${ENV_FILE}"

deploy 1 latest
expect_log "is not vX.Y.Z"
deploy 1 v9.9.9
expect_log "no tag v9.9.9"
deploy 1 v0.0.7
expect_log "is a lightweight tag"

deploy 0 v0.0.1
expect_state v0.0.1 ""
expect_serving one 0.0.1
expect_log "backup: no running release"
expect_log "deploy: memory: "

deploy 0 v0.0.2
expect_state v0.0.2 v0.0.1
expect_serving two 0.0.2
expect_log "before-v0.0.2.dump"
if [ -n "$(find "${SKILLFORGE_DEPLOY_DIR}/backups" -name '*-before-v0.0.2.dump' -size +0 2> /dev/null)" ]; then
  ok "a pg_dump was taken before v0.0.2's migrations"
else
  bad "no pg_dump before v0.0.2"
fi
expect_migrations "one two"

deploy 2 v0.0.3
expect_log "not healthy: app(unhealthy)"
expect_log "rolled back to v0.0.2"
expect_state v0.0.2 v0.0.1
expect_serving two 0.0.2

deploy 2 v0.0.4
expect_log "v0.0.4 FAILED"
expect_log "rolled back to v0.0.2"
expect_state v0.0.2 v0.0.1
expect_serving two 0.0.2

deploy 2 v0.0.5
expect_log "still waiting for: app:8080/"
expect_state v0.0.2 v0.0.1
expect_serving two 0.0.2
# Each release migrates once, and a rollback runs no migration: v0.0.3 and v0.0.5 migrated before failing, and
# v0.0.4's migrate recorded itself, then failed.
expect_migrations "one two three four five"

mkdir "${SKILLFORGE_DEPLOY_DIR}/state/lock"
printf '%s\n' "$$" > "${SKILLFORGE_DEPLOY_DIR}/state/lock/pid"
deploy 1 v0.0.6
expect_log "another deploy is running"
rm -rf "${SKILLFORGE_DEPLOY_DIR}/state/lock"

deploy 0 rollback
expect_log "migrations: skipped"
expect_state v0.0.1 v0.0.2
expect_serving one 0.0.1
expect_migrations "one two three four five"

# The memory check only reads (here a fake /proc/meminfo): a 2 GiB host without swap gets the warning, the same host
# with the 2 GiB swap file of AWS staging's first boot doesn't, and neither changes status's exit code.
printf 'MemTotal:        2010000 kB\nSwapTotal:             0 kB\n' > "${WORK}/meminfo-noswap"
printf 'MemTotal:        2010000 kB\nSwapTotal:       2097148 kB\n' > "${WORK}/meminfo-swap"
SKILLFORGE_DEPLOY_MEMINFO="${WORK}/meminfo-noswap" deploy 0 status
expect_log "memory: 1962 MiB, swap: 0 MiB"
expect_log "WARNING: no swap on a host with under 4 GiB of memory"
SKILLFORGE_DEPLOY_MEMINFO="${WORK}/meminfo-swap" deploy 0 status
expect_log "memory: 1962 MiB, swap: 2047 MiB"
if grep -qF "WARNING: no swap" "${LAST}"; then bad "a host with swap got the no-swap warning"; else ok "a host with swap: no warning"; fi

# As the workflow runs it: the script on stdin.
STEP=$((STEP + 1))
LAST="${WORK}/step${STEP}.log"
code=0
bash -s -- v0.0.6 < "${DEPLOY}" > "${LAST}" 2>&1 || code=$?
if [ "${code}" = 0 ]; then ok "bash -s -- v0.0.6 < deploy.sh -> exit 0"; else bad "bash -s -- v0.0.6 < deploy.sh -> exit ${code}"; sed 's/^/    | /' "${LAST}"; fi
expect_state v0.0.6 v0.0.1
expect_serving six 0.0.6

kept="$(find "${SKILLFORGE_DEPLOY_DIR}/releases" -mindepth 1 -maxdepth 1 -printf '%f\n' | sort | paste -sd ' ' -)"
if [ "${kept}" = "v0.0.1 v0.0.6" ]; then ok "releases kept: ${kept}"; else bad "releases kept: '${kept}', expected 'v0.0.1 v0.0.6'"; fi
left="$(docker image ls --format '{{.Tag}}' "skillforge-${P}" | tr -d '\r' | sort | paste -sd ' ' -)"
if [ "${left}" = "0.0.1 0.0.6" ]; then ok "images kept: ${left}"; else bad "images kept: '${left}', expected '0.0.1 0.0.6'"; fi
lines="$(wc -l < "${SKILLFORGE_DEPLOY_DIR}/state/history.tsv" | tr -d ' ')"
if [ "${lines}" = 7 ]; then ok "history.tsv has the 7 deploys that got past the checks"; else bad "history.tsv has ${lines} lines, expected 7"; cat "${SKILLFORGE_DEPLOY_DIR}/state/history.tsv"; fi

# ---------------------------------------------------------------- the knowledge step (real pipeline mode)

python_calls() {
  MSYS_NO_PATHCONV=1 docker exec "$(app)" cat /data/python-calls 2> /dev/null | tr -d '\r' || true
}

# The releases so far predate the step (no data/skillforge_data/seed_knowledge.py, no --require-knowledge): a real-
# mode deploy of one warns and skips it.
printf 'SKILLFORGE_PIPELINE=real\nOPENROUTER_API_KEY=test-deploy-dummy\n' >> "${ENV_FILE}"
deploy 0 v0.0.6
expect_log "WARNING: knowledge: v0.0.6 has no knowledge seed or check (it predates them); skipped"
if [ -z "$(python_calls)" ]; then ok "knowledge: nothing run for a release from before the step"; else bad "knowledge: ran for v0.0.6: $(python_calls)"; fi

# From here on the releases have the loader and the check.
mkdir -p "${SRC}/data/skillforge_data" "${SRC}/devops/docker"
printf '# the toy loader (the real one is Data Engineering'"'"'s)\n' > "${SRC}/data/skillforge_data/seed_knowledge.py"
printf '# the toy check: --require-knowledge\n' > "${SRC}/devops/docker/worker_check.py"
release v0.0.8 eight seed-writes-nothing
release v0.0.9 nine
git -C "${SRC}" push --quiet origin main --tags

# A seed that leaves the knowledge base empty fails the check: a failed deploy, rolled back.
deploy 2 v0.0.8
expect_log "toy seed: wrote nothing"
expect_log "worker: knowledge base EMPTY"
expect_log "knowledge: the worker sees no usable knowledge base"
expect_log "rolled back to v0.0.6"
expect_state v0.0.6 v0.0.1
expect_serving six 0.0.6

# An empty knowledge base is seeded once, with the release's data/ mounted; then the check passes.
deploy 0 v0.0.9
expect_log "toy seed: 71 chunks"
expect_log "worker: knowledge ok (71 chunks)"
expect_state v0.0.9 v0.0.6
expect_serving nine 0.0.9
# Idempotent: the next deploy leaves a knowledge base with chunks as it is.
deploy 0 v0.0.9
expect_log "toy seed: skip, the knowledge base has chunks"
expect_log "worker: knowledge ok (71 chunks)"
seeds="$(python_calls | grep -c -- '-m skillforge_data.seed_knowledge --apply --if-empty' || true)"
if [ "${seeds}" = 3 ]; then ok "knowledge: the seed ran once per real-mode deploy, always with --apply --if-empty"; else bad "knowledge: ${seeds} seed runs, expected 3"; fi

# Fake pipeline mode (the shell wins over production.env, as in compose): no knowledge step.
before="$(python_calls | wc -l | tr -d ' ')"
SKILLFORGE_PIPELINE=fake deploy 0 v0.0.9
expect_log "knowledge: not needed (SKILLFORGE_PIPELINE is not real)"
after="$(python_calls | wc -l | tr -d ' ')"
if [ "${before}" = "${after}" ]; then ok "knowledge: nothing run in fake mode"; else bad "knowledge: ran in fake mode"; fi

# Pull mode: v0.0.2's image only in a local registry, then deployed from there.
# Docker Desktop's daemon runs in a VM: it can't reach a port published on the host's 127.0.0.1, and it allows
# plain-HTTP registries only there. A Linux daemon (the CI runner's) can.
if docker info --format '{{.OperatingSystem}}' | grep -q 'Docker Desktop'; then
  say "SKIP pull mode: Docker Desktop's daemon can't reach a registry on 127.0.0.1 (the deploy-test workflow runs it on Linux)"
else
  docker run -d --name "${P}-registry" -p 127.0.0.1::5000 "${REGISTRY_IMAGE}" > /dev/null
  reg="$(docker port "${P}-registry" 5000/tcp | tr -d '\r' | head -n 1)"
  reg="127.0.0.1:${reg##*:}"
  git -C "${SKILLFORGE_DEPLOY_DIR}/repo" worktree add --quiet --detach "${WORK}/build-v0.0.2" v0.0.2
  docker build --quiet -t "${reg}/skillforge-${P}:0.0.2" "${WORK}/build-v0.0.2/app" > /dev/null
  pushed=no
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if docker push --quiet "${reg}/skillforge-${P}:0.0.2" > /dev/null 2>&1; then pushed=yes; break; fi
    sleep 1
  done
  [ "${pushed}" = yes ] || bad "could not push to the local registry ${reg}"
  docker image rm "${reg}/skillforge-${P}:0.0.2" > /dev/null
  if docker image inspect "skillforge-${P}:0.0.2" > /dev/null 2>&1; then
    bad "skillforge-${P}:0.0.2 should have been pruned before the pull test"
  fi
  SKILLFORGE_DEPLOY_REGISTRY="${reg}" deploy 0 v0.0.2
  expect_log "pull ${reg}/skillforge-${P}:0.0.2"
  expect_state v0.0.2 v0.0.9   # after the knowledge step's deploys; a real-mode deploy of a release from before it
  expect_serving two 0.0.2
fi

echo
if [ "${FAILS}" = 0 ]; then
  say "all checks passed"
else
  say "${FAILS} check(s) FAILED"
  exit 1
fi


#!/usr/bin/env bash
# Deploys a SkillForge release tag to a Docker Compose host, and rolls back by itself when the new release is not
# healthy (OPS-07). Any Linux host, or Windows with Git Bash, that runs Docker with Compose v2+ and git; no cloud
# provider is assumed. Host setup and the runbook: devops/deploy/README.md.
#
#   bash deploy.sh <tag>      deploy vX.Y.Z or vX.Y.Z-rc.N; if it is not healthy, start the running tag again
#   bash deploy.sh rollback   start the recorded previous tag again, without its migrations (the same checks)
#   bash deploy.sh status     the recorded tags, the last deploys and the containers
#
# The deploy workflow (.github/workflows/deploy.yml) runs this same file over SSH, from the tag being deployed:
#   ssh <host> 'bash -s -- <tag>' < devops/deploy/deploy.sh
#
# On the host, under SKILLFORGE_DEPLOY_DIR (default ~/skillforge):
#   repo/               a clone of the repository, made once by hand (README.md, "Host setup")
#   production.env      the stack's settings and secrets (chmod 600; never in git)
#   releases/<tag>/     one checkout per release (a git worktree of repo/); the current and previous are kept
#   state/current       the tag running now          state/previous   the tag that ran before it
#   state/history.tsv   one line per deploy: UTC time, tag, result, and the tag running afterwards
#   backups/            a pg_dump taken before each deploy's migrations (the last 5)
#   logs/               one log per run
#
# The steps: fetch the tag (annotated; v* tags are immutable) -> check out its release -> backend/ and
# frontend/ at the commits the release pins (devops/release/sources.env) -> check production.env -> build the
# images (or pull them from SKILLFORGE_DEPLOY_REGISTRY) -> pg_dump -> migrations -> compose up with the
# production profile -> wait for every container and the HTTP checks -> in real pipeline mode, load the starter
# knowledge base if it is empty and check that the worker sees it -> record the tag.
# The running stack is not touched before the migrations. When anything fails from there on, the tag that was
# running is started again from its own checkout and images, WITHOUT its migrate service (an older Alembic
# refuses a schema it doesn't know), and checked the same way. Migrations are not undone: each release must
# work with the next release's schema (README.md, "Migrations and rollback").
#
# Exit codes:
#   0  deployed and healthy
#   1  refused, or failed before the running stack was touched (bad tag, fetch, settings, build, backup)
#   2  not healthy; rolled back, and the previous tag is healthy again
#   3  not healthy, and no healthy rollback (no previous tag, or it failed too): a person must look
#
# Settings, from the environment (all optional):
#   SKILLFORGE_DEPLOY_DIR       the deploy folder (default ~/skillforge)
#   SKILLFORGE_DEPLOY_PROJECT   the compose project (default skillforge): its volumes hold the data
#   SKILLFORGE_DEPLOY_REGISTRY  pull skillforge-* images as <registry>/<image>:<version> instead of building them
#   SKILLFORGE_DEPLOY_TIMEOUT   seconds to wait until healthy (default 600)
#   SKILLFORGE_DEPLOY_CHECKS    HTTP checks, "service:port/path ..." (default "api:8000/health web:3000/");
#                               the port is the container's, the address is the one compose publishes
#   SKILLFORGE_DEPLOY_SKIP_BACKUP=1   no pg_dump before the migrations
#   SKILLFORGE_DEPLOY_MEMINFO   where memory and swap are read from (default /proc/meminfo; test-deploy.sh's fakes)
#
# No value from production.env is ever printed: this script reads only its variable NAMES, and never runs
# `set -x` or `docker compose config` without --quiet, --services or --images.
set -euo pipefail

TAG_RE='^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-rc\.[1-9][0-9]*)?$'

say() { printf 'deploy: %s\n' "$*"; }
die() { printf 'deploy: ERROR: %s\n' "$1" >&2; exit "${2:-1}"; }

DIR="${SKILLFORGE_DEPLOY_DIR:-${HOME}/skillforge}"
REPO="${DIR}/repo"
ENV_FILE="${DIR}/production.env"
STATE="${DIR}/state"
RELEASES="${DIR}/releases"
PROJECT="${SKILLFORGE_DEPLOY_PROJECT:-skillforge}"
REGISTRY="${SKILLFORGE_DEPLOY_REGISTRY:-}"
TIMEOUT="${SKILLFORGE_DEPLOY_TIMEOUT:-600}"
CHECKS="${SKILLFORGE_DEPLOY_CHECKS-api:8000/health web:3000/}"
MEMINFO="${SKILLFORGE_DEPLOY_MEMINFO:-/proc/meminfo}"
KEEP_BACKUPS=5
# Compose secrets read these from the environment, and compose refuses to create their service while one is
# UNSET. A missing one is set to empty (no key) only when neither this shell nor production.env has it: an
# exported empty value would hide production.env's.
SECRET_VARS=(OPENROUTER_API_KEY ONCALL_TELEGRAM_BOT_TOKEN ONCALL_TELEGRAM_CHAT_ID)

# A path as Docker and git see it: C:/... under Git Bash on Windows, unchanged elsewhere.
native() {
  if command -v cygpath > /dev/null 2>&1; then cygpath -m "$1"; else printf '%s\n' "$1"; fi
}

# ---------------------------------------------------------------- the release compose runs

# use_release <tag>: dc() then runs that release's compose files with its images and build contexts.
use_release() {
  REL_TAG="$1"
  REL="${RELEASES}/$1"
  export SKILLFORGE_IMAGE_TAG="${1#v}"
  DEPLOY_ROOT="$(native "${REL}")"
  # backend/ and frontend/ from the release itself once they are on main, else from the pinned export
  # (devops/demo/fetch-sources.sh, run by fetch_sources).
  if [ -f "${REL}/backend/app/main.py" ]; then SKILLFORGE_BACKEND_SRC=./backend; else SKILLFORGE_BACKEND_SRC=./.demo/src/backend; fi
  if [ -f "${REL}/frontend/package.json" ]; then DEPLOY_FRONTEND_CONTEXT=./frontend; else DEPLOY_FRONTEND_CONTEXT=./.demo/src/frontend; fi
  export DEPLOY_ROOT SKILLFORGE_BACKEND_SRC DEPLOY_FRONTEND_CONTEXT
  FILES=(-f "${DEPLOY_ROOT}/compose.yaml" -f "${DEPLOY_ROOT}/devops/deploy/compose.production.yaml")
  # Listed, never started (its services need the monitoring profile): monitoring runs in the same project, so
  # without its file `up --remove-orphans` would delete it.
  if [ -f "${REL}/devops/monitoring/compose.monitoring.yaml" ]; then
    FILES+=(-f "${DEPLOY_ROOT}/devops/monitoring/compose.monitoring.yaml")
  fi
}

dc() {
  docker compose --project-name "${PROJECT}" --project-directory "${DEPLOY_ROOT}" \
    --env-file "$(native "${ENV_FILE}")" "${FILES[@]}" --profile production "$@"
}

# ---------------------------------------------------------------- state

state_get() { if [ -f "${STATE}/$1" ]; then tr -d '\r\n' < "${STATE}/$1"; fi; }
state_set() {
  printf '%s\n' "$2" > "${STATE}/$1.tmp"
  mv -f "${STATE}/$1.tmp" "${STATE}/$1"
}
# record <tag> <result>: one line of state/history.tsv, with what runs afterwards.
record() {
  printf '%s\t%s\t%s\trunning=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "$2" "$(state_get current)" \
    >> "${STATE}/history.tsv"
}

lock() {
  if ! mkdir "${STATE}/lock" 2> /dev/null; then
    local pid
    pid="$(cat "${STATE}/lock/pid" 2> /dev/null || true)"
    if [ -n "${pid}" ] && kill -0 "${pid}" 2> /dev/null; then
      die "another deploy is running (pid ${pid}); wait for it"
    fi
    say "WARNING: removing a stale lock (pid ${pid:-unknown} is not running)"
    rm -rf "${STATE}/lock"
    mkdir "${STATE}/lock" || die "can't take the lock ${STATE}/lock"
  fi
  printf '%s\n' "$$" > "${STATE}/lock/pid"
  trap 'rm -rf "${STATE}/lock"' EXIT
  trap 'exit 130' INT TERM HUP
}

# ---------------------------------------------------------------- the steps

# fetch_tag <tag>: prints the tag's commit. Tags are never moved (the release-tags-immutable ruleset), so the
# fetch does not force: a tag that changed upstream fails here instead of being deployed.
fetch_tag() {
  local tag="$1" type
  git -C "${REPO}" fetch --quiet --tags origin \
    || die "git fetch failed in ${REPO} (network, or the clone's remote: README.md, Host setup)"
  type="$(git -C "${REPO}" cat-file -t "refs/tags/${tag}" 2> /dev/null || true)"
  [ -n "${type}" ] || die "no tag ${tag} on origin"
  [ "${type}" = tag ] || die "${tag} is a lightweight tag; releases are annotated (devops/release.md)"
  git -C "${REPO}" rev-parse "refs/tags/${tag}^{commit}"
}

# checkout <tag> <commit>: releases/<tag>, a detached worktree of repo/ at the tag's commit.
checkout() {
  local tag="$1" commit="$2" rel="${RELEASES}/$1"
  if [ -e "${rel}" ]; then
    [ "$(git -C "${rel}" rev-parse HEAD 2> /dev/null || true)" = "${commit}" ] \
      || die "${rel} is not ${tag}'s commit ${commit:0:12}: remove it (git -C ${REPO} worktree remove --force ${rel}) and deploy again"
    [ -z "$(git -C "${rel}" status --porcelain --untracked-files=no)" ] \
      || die "${rel} has local changes: a release is deployed as tagged. Remove the worktree and deploy again"
    say "release ${tag}: ${rel} (checked out before)"
  else
    git -C "${REPO}" worktree add --quiet --detach "$(native "${rel}")" "${commit}" \
      || die "git worktree add ${rel} failed"
    say "release ${tag}: commit ${commit:0:12} checked out in ${rel}"
  fi
  local file
  for file in compose.yaml devops/deploy/compose.production.yaml devops/deploy/production.env.example; do
    [ -f "${rel}/${file}" ] || die "${tag} has no ${file}: it predates OPS-07, so this script can't deploy it"
  done
}

# backend/ and frontend/ at the commits the release pins, as the release workflow builds them.
fetch_sources() {
  local out
  local -a refs
  if [ ! -f "${REL}/devops/release/sources.env" ]; then
    say "sources: everything comes from ${REL_TAG}"
    return 0
  fi
  out="$(cd "${REL}" && bash devops/release/sources.sh)" || die "devops/release/sources.sh refused ${REL_TAG}'s sources.env"
  mapfile -t refs <<< "${out}"
  (cd "${REL}" && env "${refs[@]}" bash devops/demo/fetch-sources.sh) || die "could not fetch backend/ and frontend/"
}

# env_value <NAME>: the value compose uses for a setting that is not a secret: this shell's when it has the variable
# (even empty; compose lets it win over production.env), else production.env's last NAME= line, with the quotes
# compose would remove. Only for APP_ENV and SKILLFORGE_PIPELINE; never printed.
env_value() {
  local name="$1" value
  if [ -n "${!name+set}" ]; then
    printf '%s\n' "${!name}"
    return 0
  fi
  value="$(tr -d '\r' < "${ENV_FILE}" | sed -n -E "s/^${name}=(.*)\$/\\1/p" | tail -n 1)"
  case "${value}" in
    \"*\" | \'*\')
      value="${value:1}"
      value="${value%?}"
      ;;
  esac
  printf '%s\n' "${value}"
}

# check_app_env: APP_ENV must be exactly staging or production. Backend runs its deployment checks only then
# (development, the compose default, checks nothing), so a host refuses anything else. compose lets a variable set in
# this shell win over production.env, so when the shell has APP_ENV (even empty), that is the value checked; otherwise
# the file's last APP_ENV line, with the quotes compose would remove. The one value this script reads (not a
# secret), and it is never printed.
check_app_env() {
  local value where="${ENV_FILE}"
  [ -z "${APP_ENV+set}" ] || where="this shell's APP_ENV"
  value="$(env_value APP_ENV)"
  case "${value}" in
    staging | production) ;;
    *) die "APP_ENV must be exactly staging or production on a deploy host (${where}: another value, or none). Backend skips its deployment checks otherwise (devops/deploy/production.env.example)" ;;
  esac
}

# Every variable production.env.example leaves empty needs a value in production.env. Names only: no value is
# read into this script (APP_ENV aside, check_app_env).
check_env() {
  local name
  local -a missing=()
  [ -f "${ENV_FILE}" ] || die "no ${ENV_FILE}: copy devops/deploy/production.env.example there and fill it in"
  if [ "$(uname -s)" = Linux ] && [ -n "$(find "${ENV_FILE}" -perm /077)" ]; then
    die "${ENV_FILE} can be read by other users: chmod 600 ${ENV_FILE}"
  fi
  while IFS= read -r name; do
    grep -qE "^${name}=[^[:space:]]" "${ENV_FILE}" || missing+=("${name}")
  done < <(tr -d '\r' < "${REL}/devops/deploy/production.env.example" | sed -n -E 's/^([A-Z][A-Z0-9_]*)=[[:space:]]*$/\1/p')
  [ "${#missing[@]}" = 0 ] \
    || die "${ENV_FILE} needs a value for: ${missing[*]} (see ${REL_TAG}'s devops/deploy/production.env.example)"
  check_app_env
  if grep -qE '^SKILLFORGE_PIPELINE=real' "${ENV_FILE}" && [ -z "${OPENROUTER_API_KEY:-}" ] \
    && ! grep -qE '^OPENROUTER_API_KEY=[^[:space:]]' "${ENV_FILE}"; then
    die "SKILLFORGE_PIPELINE=real needs OPENROUTER_API_KEY in ${ENV_FILE}"
  fi
  for name in "${SECRET_VARS[@]}"; do
    if [ -z "${!name+set}" ] && ! grep -qE "^${name}=" "${ENV_FILE}"; then
      export "${name}="
    fi
  done
  dc config --quiet || die "the compose files don't validate with production.env"
}

# The host's memory and swap, printed on every deploy and by `status`. Only read: nothing here changes the host. In
# real LLM mode the api and the worker each load the embedding model, and on a 2 GiB host (AWS staging's t3.small)
# that fits only with the swap file its first boot makes (devops/aws/terraform/files/user-data.sh, swap_gb). So a
# host under 4 GiB without swap gets a warning. Never a refusal: the deploy goes on, as it does without backups.
check_memory() {
  local mem swap
  if [ ! -r "${MEMINFO}" ]; then
    say "memory: unknown (no ${MEMINFO})"
    return 0
  fi
  mem="$(awk '$1 == "MemTotal:" { print int($2 / 1024) }' "${MEMINFO}")"
  swap="$(awk '$1 == "SwapTotal:" { print int($2 / 1024) }' "${MEMINFO}")"
  if ! [[ "${mem}" =~ ^[0-9]+$ && "${swap}" =~ ^[0-9]+$ ]]; then
    say "memory: unknown (${MEMINFO} has no MemTotal or SwapTotal line)"
    return 0
  fi
  say "memory: ${mem} MiB, swap: ${swap} MiB"
  if [ "${swap}" = 0 ] && [ "${mem}" -lt 4096 ]; then
    say "WARNING: no swap on a host with under 4 GiB of memory: in real LLM mode the api and the worker each load the embedding model, and a peak can get a container killed. Add a swap file (devops/aws/README.md, Troubleshooting: Memory)"
  fi
}

# Builds the release's skillforge-* images, or pulls them; pulls the pinned third-party images that are missing.
images() {
  local list img
  list="$(dc config --images | tr -d '\r' | sort -u)"
  if [ -n "${REGISTRY}" ]; then
    for img in ${list}; do
      case "${img}" in
        skillforge-*)
          say "pull ${REGISTRY}/${img}"
          docker pull --quiet "${REGISTRY}/${img}" > /dev/null || die "docker pull ${REGISTRY}/${img} failed"
          docker tag "${REGISTRY}/${img}" "${img}" || die "docker tag ${img} failed"
          ;;
      esac
    done
  else
    say "build: the images of ${REL_TAG} (tag ${SKILLFORGE_IMAGE_TAG})"
    dc build || die "the build failed"
  fi
  for img in ${list}; do
    case "${img}" in
      skillforge-*) ;;
      *) docker image inspect "${img}" > /dev/null 2>&1 || docker pull --quiet "${img}" > /dev/null || die "docker pull ${img} failed" ;;
    esac
  done
  for img in ${list}; do
    docker image inspect "${img}" > /dev/null 2>&1 || die "image ${img} is missing"
  done
}

# backup <running tag> <new tag>: pg_dump of the running stack's database before the migrations change it.
backup() {
  local running="$1" tag="$2" file
  if [ "${SKILLFORGE_DEPLOY_SKIP_BACKUP:-0}" = 1 ]; then
    say "backup: skipped (SKILLFORGE_DEPLOY_SKIP_BACKUP=1)"
    return 0
  fi
  if [ -z "${running}" ] || [ ! -d "${RELEASES}/${running}" ]; then
    say "backup: no running release, so nothing to back up"
    return 0
  fi
  use_release "${running}"
  if ! dc ps --status running --services 2> /dev/null | tr -d '\r' | grep -qx postgres; then
    say "backup: postgres is not running, so nothing to back up"
    return 0
  fi
  mkdir -p "${DIR}/backups"
  file="${DIR}/backups/$(date -u +%Y%m%dT%H%M%SZ)-before-${tag}.dump"
  # shellcheck disable=SC2016 # expanded by the container's shell
  if ! (umask 077 && dc exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "${file}.part"); then
    rm -f "${file}.part"
    die "backup: pg_dump failed; nothing was changed (SKILLFORGE_DEPLOY_SKIP_BACKUP=1 deploys without it)"
  fi
  mv -f "${file}.part" "${file}"
  say "backup: ${file} ($(wc -c < "${file}" | tr -d ' ') bytes)"
  # shellcheck disable=SC2012 # our own file names: no spaces or newlines
  ls -1t "${DIR}"/backups/*.dump | tail -n "+$((KEEP_BACKUPS + 1))" | while IFS= read -r file; do rm -f "${file}"; done
}

# healthy [service ...]: every container of the release is up (healthy where it has a health check; one-shots
# exited 0), runs this version's skillforge-* image, and every HTTP check answers 2xx. The services named are not
# expected to run. Waits up to TIMEOUT seconds; fails at once on an unhealthy container or a failed one-shot.
healthy() {
  local end=$((SECONDS + TIMEOUT)) services line service state health code image pending bad check svc port path addr
  local skip=" $* "
  services="$(dc config --services | tr -d '\r')"
  while :; do
    pending=""
    bad=""
    for service in ${services}; do
      case "${skip}" in *" ${service} "*) continue ;; esac
      line="$(dc ps --all --format '{{.State}}|{{.Health}}|{{.ExitCode}}|{{.Image}}' "${service}" 2> /dev/null | tr -d '\r' | head -n 1)"
      IFS='|' read -r state health code image <<< "${line}"
      case "${state}" in
        running)
          case "${health}" in
            "" | healthy) ;;
            starting) pending+=" ${service}" ;;
            *) bad+=" ${service}(${health})" ;;
          esac
          ;;
        exited) [ "${code}" = 0 ] || bad+=" ${service}(exit ${code})" ;;
        "" | created | restarting) pending+=" ${service}" ;;
        *) bad+=" ${service}(${state})" ;;
      esac
      case "${image}" in
        skillforge-*:"${SKILLFORGE_IMAGE_TAG}") ;;
        skillforge-*) bad+=" ${service}(image ${image}, not :${SKILLFORGE_IMAGE_TAG})" ;;
      esac
    done
    if [ -n "${bad}" ]; then
      say "not healthy:${bad}"
      return 1
    fi
    if [ -z "${pending}" ]; then
      for check in ${CHECKS}; do
        svc="${check%%:*}"
        port="${check#*:}"
        path="/${port#*/}"
        port="${port%%/*}"
        addr="$(dc port "${svc}" "${port}" 2> /dev/null | tr -d '\r' | head -n 1 || true)"
        if [ -z "${addr}" ] || ! curl -fsS --max-time 10 -o /dev/null "http://${addr}${path}" 2> /dev/null; then
          pending+=" ${svc}:${port}${path}"
        fi
      done
      if [ -z "${pending}" ]; then
        say "healthy: every container${CHECKS:+, and ${CHECKS}}"
        return 0
      fi
    fi
    if [ "${SECONDS}" -ge "${end}" ]; then
      say "not healthy after ${TIMEOUT} s; still waiting for:${pending}"
      return 1
    fi
    sleep 3
  done
}

# What failed, for the log: the containers and the last lines of each one's output.
diagnose() {
  dc ps --all || true
  dc logs --no-color --tail=40 || true
}

# migrate_up <yes|no>: the release's migrate service once (yes), then compose up and the health checks. The
# other services wait for migrate to exit 0; with --scale migrate=0 they start without running it again.
migrate_up() {
  if [ "$1" = yes ]; then
    say "migrations: the migrate service of ${REL_TAG}"
    dc run --rm --no-TTY migrate || return 1
  else
    say "migrations: skipped; the schema stays as it is"
  fi
  dc up --detach --remove-orphans --no-build --scale migrate=0 && healthy migrate
}

# knowledge: in real pipeline mode, the knowledge base the worker's retrieval reads must have chunks, or every
# design has no passages, so no references and no sources ("grounded skills"). It loads Data Engineering's starter
# set (data/skillforge_data/seed_knowledge.py: AI's 71 reviewed fixture passages, vectors included, no model or
# network) with --apply --if-empty, so a knowledge base that shows any chunk (an earlier seed, a crawl) is left as
# it is; then the running worker checks what it sees (worker_check.py --require-knowledge: the read-only role and
# the view, as retrieval reads them). The seed runs in a one-off container of the worker image, with the release's
# data/ mounted read-only and the worker's own DATABASE_URL (no value passes through this script), and without the
# image's entrypoint, so the provider key is not read. A failure here is a failed deploy: it rolls back.
# Fake mode (compose's default) reads no knowledge base. A release from before this step is skipped, with a warning.
knowledge() {
  if [ "$(env_value SKILLFORGE_PIPELINE)" != real ]; then
    say "knowledge: not needed (SKILLFORGE_PIPELINE is not real)"
    return 0
  fi
  if [ ! -f "${REL}/data/skillforge_data/seed_knowledge.py" ] \
    || ! grep -qF -- '--require-knowledge' "${REL}/devops/docker/worker_check.py" 2> /dev/null; then
    say "WARNING: knowledge: ${REL_TAG} has no knowledge seed or check (it predates them); skipped"
    return 0
  fi
  say "knowledge: load the starter set if the knowledge base is empty (skillforge_data.seed_knowledge --apply --if-empty)"
  # MSYS_NO_PATHCONV: Git Bash would turn the container paths into Windows ones (DEPLOY_ROOT is native already).
  if ! MSYS_NO_PATHCONV=1 dc run --rm --no-deps --no-TTY -e PYTHONDONTWRITEBYTECODE=1 -v "${DEPLOY_ROOT}/data:/seed/data:ro" \
    -w /seed/data --entrypoint python worker -m skillforge_data.seed_knowledge --apply --if-empty; then
    say "knowledge: the seed failed (data/docs/runbook.md, Starter knowledge base)"
    return 1
  fi
  if ! MSYS_NO_PATHCONV=1 dc exec -T worker python /app/devops/worker_check.py --require-knowledge; then
    say "knowledge: the worker sees no usable knowledge base"
    return 1
  fi
}

# The worktrees and images of releases that are neither current nor previous.
prune() {
  local current previous rel tag img
  current="$(state_get current)"
  previous="$(state_get previous)"
  for rel in "${RELEASES}"/v*; do
    [ -d "${rel}" ] || continue
    tag="${rel##*/}"
    if [ "${tag}" = "${current}" ] || [ "${tag}" = "${previous}" ]; then continue; fi
    git -C "${REPO}" worktree remove --force "$(native "${rel}")" 2> /dev/null || rm -rf "${rel}"
    for img in $(docker image ls --format '{{.Repository}}:{{.Tag}}' --filter "reference=skillforge-*:${tag#v}" | tr -d '\r'); do
      docker image rm "${img}" > /dev/null 2>&1 || true
    done
    say "pruned ${tag} (checkout and images)"
  done
  git -C "${REPO}" worktree prune
}

# ---------------------------------------------------------------- commands

# cmd_deploy <tag> <yes|no>: deploy the tag, with or without its migrations.
cmd_deploy() {
  local tag="$1" migrate="$2" running previous commit target
  [[ "${tag}" =~ ${TAG_RE} ]] || die "'${tag}' is not vX.Y.Z or vX.Y.Z-rc.N"
  running="$(state_get current)"
  previous="$(state_get previous)"
  say "deploying ${tag} (running: ${running:-none}, previous: ${previous:-none}) to project ${PROJECT} in ${DIR}"

  commit="$(fetch_tag "${tag}")"
  checkout "${tag}" "${commit}"
  use_release "${tag}"
  fetch_sources
  check_env
  check_memory
  images
  backup "${running}" "${tag}"

  # From here on the running stack changes.
  use_release "${tag}"
  if migrate_up "${migrate}" && knowledge; then
    if [ "${running}" != "${tag}" ]; then
      [ -n "${running}" ] && state_set previous "${running}"
      state_set current "${tag}"
    fi
    record "${tag}" deployed
    say "${tag} is deployed and healthy (previous: $(state_get previous))"
    prune
    return 0
  fi

  say "${tag} FAILED"
  diagnose
  target="${running}"
  [ "${target}" = "${tag}" ] && target="${previous}"
  if [ -z "${target}" ] || [ ! -d "${RELEASES}/${target}" ]; then
    record "${tag}" "failed, nothing to roll back to"
    die "${tag} is not healthy and there is no previous release to roll back to: a person must look (deploy.sh status)" 3
  fi
  say "rolling back to ${target}"
  use_release "${target}"
  if migrate_up no; then
    [ "${target}" != "${running}" ] && state_set current "${target}"
    record "${tag}" "failed, rolled back to ${target}"
    die "${tag} was not healthy; rolled back to ${target}, which is healthy. Migrations are not undone (README.md)" 2
  fi
  diagnose
  record "${tag}" "failed, rollback to ${target} failed too"
  die "${tag} was not healthy, and the rollback to ${target} is not healthy either: a person must look" 3
}

cmd_rollback() {
  local previous
  previous="$(state_get previous)"
  [ -n "${previous}" ] || die "no previous tag is recorded in ${STATE}/previous"
  say "rollback: starting the previous tag ${previous} again, without its migrations"
  cmd_deploy "${previous}" no
}

cmd_status() {
  local current
  current="$(state_get current)"
  printf 'current:  %s\nprevious: %s\n\nlast deploys:\n' "${current:-none}" "$(state_get previous)"
  tail -n 10 "${STATE}/history.tsv" 2> /dev/null || echo "  none"
  echo
  check_memory
  if [ -n "${current}" ] && [ -d "${RELEASES}/${current}" ]; then
    use_release "${current}"
    echo
    dc ps --all
  fi
}

main() {
  # Nothing reads the terminal: over `ssh ... bash -s`, stdin is the rest of this script.
  exec < /dev/null
  unset COMPOSE_FILE COMPOSE_PROFILES COMPOSE_PROJECT_NAME COMPOSE_ENV_FILES
  [[ "${PROJECT}" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || die "SKILLFORGE_DEPLOY_PROJECT '${PROJECT}' is not a compose project name"
  [[ "${TIMEOUT}" =~ ^[1-9][0-9]*$ ]] || die "SKILLFORGE_DEPLOY_TIMEOUT must be a number of seconds"
  case "${1:-}" in
    "" | -h | --help | help)
      sed -n '2,48p' "${BASH_SOURCE[0]:-}" 2> /dev/null || echo "usage: deploy.sh <tag> | rollback | status"
      return 0
      ;;
  esac
  command -v docker > /dev/null || die "docker is not installed"
  command -v git > /dev/null || die "git is not installed"
  docker compose version > /dev/null 2>&1 || die "docker compose (v2+) is not available"
  [ -d "${REPO}/.git" ] || die "no clone at ${REPO}: README.md, Host setup"
  mkdir -p "${STATE}" "${RELEASES}" "${DIR}/logs"
  if [ "$1" = status ]; then
    cmd_status
    return 0
  fi
  lock
  local log
  log="${DIR}/logs/$(date -u +%Y%m%dT%H%M%SZ)-${1//[^A-Za-z0-9.-]/_}.log"
  exec > >(tee -a "${log}") 2>&1
  say "log: ${log}"
  case "$1" in
    rollback) cmd_rollback ;;
    *) cmd_deploy "$1" yes ;;
  esac
}

main "$@"

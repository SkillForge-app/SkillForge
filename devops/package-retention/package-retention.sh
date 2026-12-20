#!/usr/bin/env bash
# Package retention (DevOps): deletes old and taken-down skill packages. Run from anywhere; works on the repo root.
#
#   bash devops/package-retention/package-retention.sh secrets [--rotate]   make the job's 3 secret files (once)
#   bash devops/package-retention/package-retention.sh up                   build, set up the role and the S3 identity,
#                                                                           start the daily marking, then deletion (+ deps)
#   bash devops/package-retention/package-retention.sh down                 stop and remove the retention services only
#
# A run now (dry run unless --apply):
#   docker compose -f compose.yaml -f compose.package-retention.yaml run --rm package-retention run [--apply]
#
# Needs bash, Docker with compose v2, python3 (or python) on the host, .env (cp .env.example .env), Backend's tables
# migrated (`docker compose --profile api up migrate`, which builds skillforge-api, the image Backend's marking runs in)
# and Backend's source where migrate is built from (SKILLFORGE_BACKEND_SRC, default ./backend: `up` runs its
# scripts/retention_permissions.sql). On Windows, Git Bash.
# COMPOSE_PROJECT_NAME, if set, picks the compose project (default: compose.yaml's `name`). The tests: test-stack.sh.
# What it deletes and why: README.md.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."
SECRETS="${PACKAGE_RETENTION_SECRETS_DIR:-./devops/package-retention/.secrets}"
PROJECT="${COMPOSE_PROJECT_NAME:-skillforge}"
# Git Bash would turn /app/... arguments into Windows paths before docker sees them.
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
export PACKAGE_RETENTION_SECRETS_DIR="${SECRETS}"
NAMES="package_retention_db_password package_retention_s3_access_key package_retention_s3_secret_key"

log() { printf 'package-retention: %s\n' "$*" >&2; }
die() { log "$*"; exit 1; }

py() {
  if command -v python3 > /dev/null 2>&1 && python3 -c 'import sys' > /dev/null 2>&1; then
    python3 "$@"
  else
    python "$@"
  fi
}

compose() {
  docker compose -p "${PROJECT}" -f compose.yaml -f compose.package-retention.yaml "$@"
}

# Three files, letters and digits only: the role's password (48 hex), the S3 access key (20) and secret (40). The folder
# is the user's alone (0700); the files are 0644 so the containers' uid 10001 can read them on a Linux host. Existing
# files are kept unless --rotate is given.
cmd_secrets() {
  local rotate="${1:-}" name value
  mkdir -p "${SECRETS}"
  chmod 700 "${SECRETS}"
  for name in ${NAMES}; do
    if [ -s "${SECRETS}/${name}" ] && [ "${rotate}" != "--rotate" ]; then
      log "${name}: kept"
      continue
    fi
    case "${name}" in
      package_retention_db_password) value="$(py -c 'import secrets; print(secrets.token_hex(24))')" ;;
      package_retention_s3_access_key) value="$(py -c 'import secrets, string; a = string.ascii_uppercase + string.digits; print("SFPKGRET" + "".join(secrets.choice(a) for _ in range(12)))')" ;;
      package_retention_s3_secret_key) value="$(py -c 'import secrets; print(secrets.token_hex(20))')" ;;
    esac
    (umask 022 && printf '%s' "${value}" > "${SECRETS}/${name}")
    chmod 644 "${SECRETS}/${name}"
    log "${name}: written"
  done
  unset value
  log "secrets in ${SECRETS} (gitignored). After --rotate, run 'up' again: the init jobs re-apply them."
}

need_secrets() {
  local name
  for name in ${NAMES}; do
    [ -s "${SECRETS}/${name}" ] || die "${SECRETS}/${name} is missing: run 'bash devops/package-retention/package-retention.sh secrets' first"
  done
  [ -f .env ] || [ -n "${COMPOSE_ENV_FILES:-}" ] || die ".env is missing: cp .env.example .env (repo root)"
}

# wait_for <service> <healthy|exited0> <seconds>
wait_for() {
  local svc="$1" want="$2" limit="$3" waited=0 id state health code
  while [ "${waited}" -lt "${limit}" ]; do
    id="$(compose ps -a -q "${svc}" 2> /dev/null | head -n 1)"
    if [ -n "${id}" ]; then
      state="$(docker inspect -f '{{.State.Status}}' "${id}")"
      health="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "${id}")"
      code="$(docker inspect -f '{{.State.ExitCode}}' "${id}")"
      if [ "${want}" = healthy ] && [ "${health}" = healthy ]; then return 0; fi
      if [ "${want}" = exited0 ] && [ "${state}" = exited ]; then
        [ "${code}" = 0 ] && return 0
        compose logs --no-color "${svc}" >&2 || true
        die "${svc} exited with ${code}"
      fi
    fi
    sleep 2
    waited=$((waited + 2))
  done
  compose logs --no-color "${svc}" >&2 || true
  die "${svc}: not ${want} after ${limit} s"
}

cmd_up() {
  need_secrets
  local api_image="skillforge-api:${SKILLFORGE_IMAGE_TAG:-local}"
  docker image inspect "${api_image}" > /dev/null 2>&1 \
    || die "${api_image} (Backend's image, for the marking schedule) is missing: docker compose --profile api build migrate"
  compose --profile package-retention-run build package-retention
  compose --profile objectstore --profile package-retention up -d
  wait_for package-retention-db-init exited0 180
  wait_for package-retention-backend-grant exited0 180
  compose logs --no-color --no-log-prefix package-retention-backend-grant >&2 || true
  wait_for package-retention-s3-init exited0 180
  wait_for package-retention-schedule healthy 180
  wait_for package-retention-mark-schedule healthy 180
  log "up: the role, Backend's grant and the S3 identity are set up; package-retention-mark-schedule and package-retention-schedule are healthy (marks only with PACKAGE_RETENTION_MARKING_APPLY=true and RETENTION_MARKING_ENABLED=true, deletes only with PACKAGE_RETENTION_APPLY=true)"
}

cmd_down() {
  compose --profile package-retention --profile package-retention-run rm -s -f \
    package-retention package-retention-schedule package-retention-mark-schedule package-retention-db-init \
    package-retention-backend-grant package-retention-s3-init
  log "down: the retention services are removed (postgres and objectstore stay; 'docker compose down' removes them)"
}

case "${1:-}" in
  secrets) shift; cmd_secrets "$@" ;;
  up) cmd_up ;;
  down) cmd_down ;;
  *) sed -n '2,13p' "$0" >&2; exit 2 ;;
esac

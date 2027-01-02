#!/usr/bin/env bash
# The body of the SSM document skillforge-staging-deploy (ssm.tf, devops/aws/README.md). Runs on the staging host
# as root, from SSM Run Command, with one argument the document has already checked against its allowedPattern:
#
#   vX.Y.Z | vX.Y.Z-rc.N   deploy that tag        rollback   deploy.sh rollback        status   deploy.sh status
#
# It (0) has skillforge-backup (which the document installed just before) write the daily backup timer and the
# hourly storage purge timer (README.md, Backups and Storage purge), (1) writes
# ~skillforge/skillforge/production.env from every parameter under SKILLFORGE_ENV_PATH (mode 600, values never
# printed; the OpenRouter key only in real LLM mode), (2) logs the skillforge user in to ECR for this run only, and
# (3) runs THE TAG'S OWN devops/deploy/deploy.sh as skillforge, pulling the images (SKILLFORGE_DEPLOY_REGISTRY)
# instead of building them.
# deploy.sh's exit code is this script's, so SSM reports it: 0 deployed, 1 refused, 2 rolled back, 3 needs a person.
# `status` then also prints the daily backup's state (skillforge-backup status): the last run, upload and error,
# and the storage purge's `purge:` lines.
#
# Never use two opening braces in this file: SSM would substitute them (ssm.tf checks).
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root

ACTION="${1:?usage: deploy-command.sh <tag|rollback|status>}"
: "${SKILLFORGE_REGION:?}" "${SKILLFORGE_REGISTRY:?}" "${SKILLFORGE_ENV_PATH:?}" "${SKILLFORGE_REPO_URL:?}"
export SKILLFORGE_REGION
USER_NAME=skillforge
TAG_RE='^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-rc\.[1-9][0-9]*)?$'

say() { printf 'staging: %s\n' "$*"; }
die() { printf 'staging: ERROR: %s\n' "$*" >&2; exit 1; }
as_user() { sudo -u "${USER_NAME}" -H -- "$@"; }

case "${ACTION}" in
  rollback | status) ;;
  *) [[ "${ACTION}" =~ ${TAG_RE} ]] || die "'${ACTION}' is not vX.Y.Z, vX.Y.Z-rc.N, rollback or status" ;;
esac
[ -f /var/lib/skillforge/bootstrap-done ] \
  || die "the host's first boot has not finished: see /var/log/skillforge-user-data.log (Session Manager)"

# ---------------------------------------------------------------- the daily backup timer (README.md, Backups)
# Not a reason to refuse a deploy: a failure here is printed, and the deploy goes on.
if [ -n "${SKILLFORGE_BACKUP_BUCKET:-}" ] && [ -x /usr/local/sbin/skillforge-backup ]; then
  skillforge-backup install "${SKILLFORGE_BACKUP_BUCKET}" \
    || say "WARNING: the backup and purge timers could not be installed (above); there are no scheduled backups"
fi

HOME_DIR="$(getent passwd "${USER_NAME}" | cut -d: -f6)"
DIR="${HOME_DIR}/skillforge"
WORK="$(mktemp -d)"
chmod 700 "${WORK}"
# shellcheck disable=SC2317,SC2329 # called by the EXIT trap
cleanup() {
  rm -rf "${WORK}"
  as_user docker logout "${SKILLFORGE_REGISTRY}" > /dev/null 2>&1 || true
}
trap cleanup EXIT

# ---------------------------------------------------------------- the clone deploy.sh fetches tags into
as_user mkdir -p "${DIR}"
if [ ! -d "${DIR}/repo/.git" ]; then
  say "cloning ${SKILLFORGE_REPO_URL} into ${DIR}/repo (once)"
  as_user git clone --quiet "${SKILLFORGE_REPO_URL}" "${DIR}/repo"
fi
as_user git -C "${DIR}/repo" fetch --quiet --tags origin || die "git fetch failed in ${DIR}/repo"

# ---------------------------------------------------------------- production.env from Parameter Store
# Written in full on every run, so a parameter deleted in Parameter Store is gone from the file too.
(umask 077 && skillforge-aws env "${SKILLFORGE_ENV_PATH}" > "${WORK}/production.env") \
  || die "could not read the parameters under ${SKILLFORGE_ENV_PATH} (README.md, Secrets)"
# The OpenRouter key reaches the host only in real LLM mode (llm-mode.sh). In fake mode it stays in Parameter Store,
# and production.env has no key line, so the worker gets no key (deploy.sh sets it empty).
if ! grep -qx 'SKILLFORGE_PIPELINE=real' "${WORK}/production.env" \
  && grep -q '^OPENROUTER_API_KEY=' "${WORK}/production.env"; then
  (umask 077 && grep -v '^OPENROUTER_API_KEY=' "${WORK}/production.env" > "${WORK}/production.env.nokey")
  mv -f "${WORK}/production.env.nokey" "${WORK}/production.env"
  say "LLM mode is not real: the OpenRouter key stays in Parameter Store, not in production.env"
fi
install -m 600 -o "${USER_NAME}" -g "${USER_NAME}" "${WORK}/production.env" "${DIR}/production.env.new"
mv -f "${DIR}/production.env.new" "${DIR}/production.env"
say "production.env: $(wc -l < "${DIR}/production.env") settings from ${SKILLFORGE_ENV_PATH} (values not shown)"

# ---------------------------------------------------------------- which deploy.sh
if [ "${ACTION}" = rollback ] || [ "${ACTION}" = status ]; then
  SCRIPT_TAG="$(tr -d '\r\n' < "${DIR}/state/current" 2> /dev/null || true)"
  [ -n "${SCRIPT_TAG}" ] || die "nothing has been deployed here yet, so there is nothing to ${ACTION}"
else
  SCRIPT_TAG="${ACTION}"
fi
as_user git -C "${DIR}/repo" show "refs/tags/${SCRIPT_TAG}:devops/deploy/deploy.sh" > "${WORK}/deploy.sh" \
  || die "${SCRIPT_TAG} has no devops/deploy/deploy.sh (no such tag, or it predates OPS-07)"
chmod 644 "${WORK}/deploy.sh"
chmod 711 "${WORK}"

# ---------------------------------------------------------------- ECR, for this run only (logged out on exit)
if [ "${ACTION}" != status ]; then
  skillforge-aws ecr-password \
    | as_user docker login --username AWS --password-stdin "${SKILLFORGE_REGISTRY}" > /dev/null \
    || die "docker login to ${SKILLFORGE_REGISTRY} failed (the instance role's ECR permissions)"
fi

say "running ${SCRIPT_TAG}'s deploy.sh ${ACTION} as ${USER_NAME}"
rc=0
as_user env SKILLFORGE_DEPLOY_REGISTRY="${SKILLFORGE_REGISTRY}" bash "${WORK}/deploy.sh" "${ACTION}" || rc=$?
say "deploy.sh exited ${rc}"

# status also says how the daily backup is doing, so a failed one shows in deploy-staging's log without a shell
# (README.md, Backups). It only reads, and never changes status's exit code.
if [ "${ACTION}" = status ]; then
  echo
  if [ -x /usr/local/sbin/skillforge-backup ]; then
    skillforge-backup status || say "WARNING: could not read the backup's status"
  else
    echo "backup: NO skillforge-backup on this host: there are no scheduled backups"
  fi
fi
exit "${rc}"

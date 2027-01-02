#!/usr/bin/env bash
# skillforge-backup: the staging host's daily backup, and its restore (devops/aws/README.md, "Backups";
# devops/runbooks/staging-restore.md). Every run of the deploy document (ssm.tf) installs this file as
# /usr/local/sbin/skillforge-backup, and deploy-command.sh then runs `skillforge-backup install <bucket>`.
#
#   skillforge-backup install BUCKET     root: the service and its daily timer (unchanged files are left alone)
#   skillforge-backup run                as skillforge, from the timer: backup.sh, one archive, one PUT to S3
#   skillforge-backup restore [--check] ARCHIVE [--db-only] [--keep-buckets]
#                                        as skillforge, in a terminal: restore.sh -p skillforge --into-main.
#                                        --check: unpack and check the archive and the API image, change nothing
#   skillforge-backup compose ARGS...    as skillforge: docker compose on the running release, as deploy.sh runs it
#   skillforge-backup status             root, from the deploy document's `status`: the timer, the last run, the
#                                        last upload, a newer error, the newest archive on the host; on stdout
#   skillforge-backup purge              as skillforge, from the hourly purge timer: Backend's storage purge (P2-6)
#                                        in the running api container; skipped while deploy.sh's lock is held
#
# The backup and the restore are OPS-12's own scripts (devops/backup/backup.sh and restore.sh) from the RUNNING
# release's checkout, ~skillforge/skillforge/releases/<tag>/, unchanged. They expect a repository root with a .env, so
# they run from a throwaway root of symbolic links to that checkout whose .env is a link to production.env: no second
# copy of the secrets, and nothing written into the release. They hold deploy.sh's lock (state/lock) while they run,
# so a deploy and a backup never overlap; a deploy that finds the lock is refused before it changes anything.
#
# Never write two opening braces in this file: SSM would substitute them (ssm.tf checks).
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

USER_NAME=skillforge
PROJECT=skillforge
KEEP_LOCAL=2      # archives kept on the host too (the bucket keeps them backup_retention_days)
LOCK_WAIT=2700    # seconds to wait for a running deploy
STALE_AFTER=93600 # status warns when the last upload is older than this (26 hours: a daily run, plus slack)
SECRET_VARS=(OPENROUTER_API_KEY ONCALL_TELEGRAM_BOT_TOKEN ONCALL_TELEGRAM_CHAT_ID) # as deploy.sh

say() { printf 'skillforge-backup: %s\n' "$*" >&2; }
die() { printf 'skillforge-backup: ERROR: %s\n' "$*" >&2; exit 1; }

ROOT=""
LOCKED=no
PARTIAL=()
# shellcheck disable=SC2317,SC2329 # called by the EXIT trap
cleanup() {
  local path
  if [ "${LOCKED}" = yes ]; then rm -rf "${DIR}/state/lock"; fi
  if [ -n "${ROOT}" ]; then rm -rf "${ROOT}"; fi # links only: rm doesn't follow them
  for path in "${PARTIAL[@]+"${PARTIAL[@]}"}"; do rm -rf "${path}"; done
}
trap cleanup EXIT

as_skillforge() {
  [ "$(id -un)" = "${USER_NAME}" ] || die "run this as ${USER_NAME}: sudo -iu ${USER_NAME}, then skillforge-backup $1"
  DIR="$(getent passwd "${USER_NAME}" | cut -d: -f6)/skillforge"
}

current_tag() {
  local tag
  tag="$(tr -d '\r\n' < "${DIR}/state/current" 2> /dev/null || true)"
  if [ -n "${tag}" ]; then
    [[ "${tag}" =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-rc\.[0-9]+)?$ ]] || die "state/current says '${tag}', which is not a release tag"
    [ -d "${DIR}/releases/${tag}" ] || die "no checkout ${DIR}/releases/${tag}"
  fi
  printf '%s' "${tag}"
}

# compose_env <tag>: the environment deploy.sh gives docker compose for that release (use_release, check_env).
compose_env() {
  local rel="${DIR}/releases/$1" name
  [ -f "${DIR}/production.env" ] || die "no ${DIR}/production.env: has a deploy run here?"
  unset COMPOSE_FILE COMPOSE_PROFILES COMPOSE_PROJECT_NAME COMPOSE_ENV_FILES
  export SKILLFORGE_IMAGE_TAG="${1#v}" DEPLOY_ROOT="${rel}"
  if [ -f "${rel}/backend/app/main.py" ]; then SKILLFORGE_BACKEND_SRC=./backend; else SKILLFORGE_BACKEND_SRC=./.demo/src/backend; fi
  if [ -f "${rel}/frontend/package.json" ]; then DEPLOY_FRONTEND_CONTEXT=./frontend; else DEPLOY_FRONTEND_CONTEXT=./.demo/src/frontend; fi
  export SKILLFORGE_BACKEND_SRC DEPLOY_FRONTEND_CONTEXT
  for name in "${SECRET_VARS[@]}"; do
    if [ -z "${!name+set}" ] && ! grep -qE "^${name}=" "${DIR}/production.env"; then export "${name}="; fi
  done
}

# make_root <tag>: ROOT, the throwaway repository root OPS-12's scripts run from.
make_root() {
  local rel="${DIR}/releases/$1" entry base
  if [ ! -f "${rel}/devops/backup/backup.sh" ] || [ ! -f "${rel}/devops/backup/restore.sh" ]; then
    die "$1 has no devops/backup/backup.sh and restore.sh"
  fi
  compose_env "$1"
  ROOT="$(mktemp -d "${DIR}/.backup-root.XXXXXX")"
  for entry in "${rel}"/* "${rel}"/.[!.]*; do
    [ -e "${entry}" ] || continue
    base="${entry##*/}"
    case "${base}" in .env | .git) continue ;; esac
    ln -s "${entry}" "${ROOT}/${base}"
  done
  ln -s "${DIR}/production.env" "${ROOT}/.env"
}

# deploy.sh's lock: a directory with the holder's pid. A deploy that finds it waits for nobody: it is refused.
take_lock() {
  local lock="${DIR}/state/lock" pid waited=0
  mkdir -p "${DIR}/state"
  until mkdir "${lock}" 2> /dev/null; do
    pid="$(cat "${lock}/pid" 2> /dev/null || true)"
    if [ -z "${pid}" ]; then
      sleep 2 # the holder may not have written its pid yet
      pid="$(cat "${lock}/pid" 2> /dev/null || true)"
    fi
    if [ -n "${pid}" ] && kill -0 "${pid}" 2> /dev/null; then
      [ "${waited}" -lt "${LOCK_WAIT}" ] || die "a deploy has held ${lock} for ${LOCK_WAIT} s (pid ${pid}): giving up"
      [ "${waited}" -gt 0 ] || say "a deploy is running (pid ${pid}): waiting for it"
      sleep 30
      waited=$((waited + 30))
    else
      say "WARNING: removing a stale lock (pid ${pid:-unknown} is not running), as deploy.sh does"
      rm -rf "${lock}"
    fi
  done
  LOCKED=yes
  printf '%s\n' "$$" > "${lock}/pid"
}

release_lock() {
  rm -rf "${DIR}/state/lock"
  LOCKED=no
}

# ---------------------------------------------------------------- install (root, from the deploy document)

CHANGED=no
# write_unit <file>: stdin becomes the file, only if it differs.
write_unit() {
  local tmp
  tmp="$(mktemp)"
  cat > "${tmp}"
  if cmp -s "${tmp}" "$1"; then
    rm -f "${tmp}"
  else
    install -m 0644 "${tmp}" "$1"
    rm -f "${tmp}"
    CHANGED=yes
  fi
}

cmd_install() {
  local bucket="${1:-}" region="${SKILLFORGE_REGION:-}"
  [ "$(id -u)" = 0 ] || die "install runs as root (the deploy document runs it)"
  [[ "${bucket}" =~ ^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$ ]] || die "usage: skillforge-backup install <bucket>"
  [[ "${region}" =~ ^[a-z]{2}(-[a-z]+)+-[0-9]$ ]] || die "SKILLFORGE_REGION is not a region: '${region}'"
  id "${USER_NAME}" > /dev/null 2>&1 || die "no user ${USER_NAME}: the first boot has not finished"

  write_unit /etc/systemd/system/skillforge-backup.service << EOF
[Unit]
Description=SkillForge staging: back up the stack and put the archive in S3 (devops/aws/README.md, Backups)
Wants=network-online.target
After=network-online.target docker.service

[Service]
Type=oneshot
User=${USER_NAME}
Environment=SKILLFORGE_REGION=${region}
Environment=SKILLFORGE_BACKUP_BUCKET=${bucket}
ExecStart=/usr/local/sbin/skillforge-backup run
TimeoutStartSec=3h
Nice=10
IOSchedulingClass=idle
NoNewPrivileges=yes
EOF
  # Persistent: when the instance was stopped at 03:15 (to save credits), the backup runs soon after it starts.
  write_unit /etc/systemd/system/skillforge-backup.timer << 'EOF'
[Unit]
Description=Back up SkillForge staging once a day (devops/aws/README.md, Backups)

[Timer]
OnCalendar=*-*-* 03:15:00 UTC
RandomizedDelaySec=10min
Persistent=true

[Install]
WantedBy=timers.target
EOF
  # P2-6: project and account deletes queue files (package objects, artifact folders) the API could not remove
  # at once; the purge retries them. Installed with the backup, by the same deploy document run.
  write_unit /etc/systemd/system/skillforge-storage-purge.service << EOF
[Unit]
Description=SkillForge staging: remove the files project and account deletes queued (devops/aws/README.md, Storage purge)
Wants=network-online.target
After=network-online.target docker.service

[Service]
Type=oneshot
User=${USER_NAME}
ExecStart=/usr/local/sbin/skillforge-backup purge
TimeoutStartSec=30min
Nice=10
NoNewPrivileges=yes
EOF
  write_unit /etc/systemd/system/skillforge-storage-purge.timer << 'EOF'
[Unit]
Description=Remove queued SkillForge files every hour (devops/aws/README.md, Storage purge)

[Timer]
OnCalendar=hourly
RandomizedDelaySec=5min
Persistent=true

[Install]
WantedBy=timers.target
EOF
  if [ "${CHANGED}" = yes ]; then
    systemctl daemon-reload
    say "backup and purge timers: written (bucket ${bucket})"
  fi
  systemctl enable --quiet --now skillforge-backup.timer skillforge-storage-purge.timer
  say "backup timer: on, next run $(systemctl show skillforge-backup.timer --property NextElapseUSecRealtime --value)"
  say "purge timer: on, next run $(systemctl show skillforge-storage-purge.timer --property NextElapseUSecRealtime --value)"
}

# ---------------------------------------------------------------- run (skillforge, from the timer)

wait_for_postgres() {
  local i
  for i in $(seq 1 60); do
    if [ -n "$(docker ps -q --filter "label=com.docker.compose.project=${PROJECT}" \
      --filter label=com.docker.compose.service=postgres --filter status=running)" ]; then
      return 0
    fi
    [ "${i}" != 1 ] || say "waiting for postgres (after a boot the stack takes a minute or two)"
    sleep 10
  done
  die "postgres of the project ${PROJECT} has not been running for 10 minutes: no backup"
}

# put_s3 <file> <bucket> <key> <sha256> <tag>: one PUT (the host may not abort a multipart upload), SSE-S3, with
# the archive's sha256 and release in the object's metadata. Credentials: the instance role (IMDSv2).
put_s3() {
  python3 - "$@" "${SKILLFORGE_REGION}" << 'PY'
import sys

import boto3
from boto3.s3.transfer import TransferConfig

path, bucket, key, sha256, release, region = sys.argv[1:7]
boto3.client("s3", region_name=region).upload_file(
    path, bucket, key,
    ExtraArgs={"ServerSideEncryption": "AES256", "Metadata": {"sha256": sha256, "release": release}},
    Config=TransferConfig(multipart_threshold=4 * 1024**3),
)
PY
}

cmd_run() {
  local bucket="${SKILLFORGE_BACKUP_BUCKET:-}" tag name daily out archive sha size
  as_skillforge run
  if [ -z "${bucket}" ] || [ -z "${SKILLFORGE_REGION:-}" ]; then
    die "SKILLFORGE_BACKUP_BUCKET and SKILLFORGE_REGION are not set: start it with sudo systemctl start skillforge-backup"
  fi
  tag="$(current_tag)"
  if [ -z "${tag}" ]; then
    say "nothing is deployed here yet: nothing to back up"
    return 0
  fi
  wait_for_postgres
  take_lock
  tag="$(current_tag)" # a deploy may have finished while we waited
  make_root "${tag}"

  daily="${DIR}/daily-backups"
  (umask 077 && mkdir -p "${daily}")
  name="staging-$(date -u +%Y%m%dT%H%M%SZ)-${tag}"
  out="${daily}/${name}"
  archive="${out}.tar.gz"
  PARTIAL=("${out}" "${archive}.part")
  say "backing up ${tag} with its own devops/backup/backup.sh"
  bash "${ROOT}/devops/backup/backup.sh" -o "${out}" > /dev/null
  release_lock

  (umask 077 && tar -C "${daily}" -czf "${archive}.part" "${name}")
  mv -f "${archive}.part" "${archive}"
  rm -rf "${out}"
  PARTIAL=()
  sha="$(sha256sum "${archive}" | cut -d' ' -f1)"
  size="$(du -h "${archive}" | cut -f1)"
  put_s3 "${archive}" "${bucket}" "daily/${name}.tar.gz" "${sha}" "${tag}"
  say "put s3://${bucket}/daily/${name}.tar.gz (${size}, sha256 ${sha})"

  find "${daily}" -maxdepth 1 -name 'staging-*.tar.gz' | LC_ALL=C sort | head -n "-${KEEP_LOCAL}" | xargs -r rm -f --
  say "done; on the host: $(find "${daily}" -maxdepth 1 -name 'staging-*.tar.gz' | wc -l) archive(s) in ${daily}"
}

# ---------------------------------------------------------------- restore (skillforge, in a terminal)

cmd_restore() {
  local check=no archive name tag dir list types rc=0 api_image
  as_skillforge restore
  if [ "${1:-}" = --check ]; then
    check=yes
    shift
  fi
  archive="${1:-}"
  [ -f "${archive}" ] || die "usage: skillforge-backup restore [--check] <staging-...tar.gz> [--db-only] [--keep-buckets]"
  shift
  for opt in "$@"; do
    case "${opt}" in --db-only | --keep-buckets) ;; *) die "unknown option ${opt}: only --db-only and --keep-buckets" ;; esac
  done
  tag="$(current_tag)"
  [ -n "${tag}" ] || die "nothing is deployed here: deploy the running tag first (runbook, step 3)"

  name="$(basename "${archive}" .tar.gz)"
  [[ "${name}" =~ ^staging-[0-9]{8}T[0-9]{6}Z-v[0-9A-Za-z.-]+$ ]] || die "${archive} is not named like a staging backup"
  dir="${DIR}/restore/${name}"
  if [ ! -d "${dir}" ]; then
    # Only plain files and folders under <name>/, nothing outside it.
    list="$(tar -tzf "${archive}")" || die "${archive} is not a readable .tar.gz"
    types="$(tar -tvzf "${archive}" | cut -c1 | LC_ALL=C sort -u | tr -d '\n')"
    [[ "${types}" =~ ^[-d]+$ ]] || die "${archive} holds links or devices: refused"
    while IFS= read -r member; do
      case "${member}" in "${name}" | "${name}/" | "${name}"/*) ;; *) die "${archive}: ${member} is outside ${name}/" ;; esac
      case "/${member}/" in */../*) die "${archive}: ${member} has '..'" ;; esac
    done <<< "${list}"
    (umask 077 && mkdir -p "${DIR}/restore")
    PARTIAL=("${dir}")
    tar -C "${DIR}/restore" --no-same-owner -xzf "${archive}"
    PARTIAL=()
  fi
  (cd "${dir}" && sha256sum --quiet -c SHA256SUMS) || die "${dir}: SHA256SUMS does not match: the backup is damaged"
  say "${name}: unpacked in ${dir}, SHA256SUMS ok ($(du -sh "${dir}" | cut -f1))"

  # restore.sh's own check, made here before anyone empties a volume: the ledger replay runs in the API image.
  api_image="skillforge-api:${tag#v}"
  docker image inspect "${api_image}" > /dev/null 2>&1 || die "no image ${api_image}: redeploy ${tag} first"
  docker run --rm --network none -e DATABASE_URL=postgresql+psycopg://probe@127.0.0.1:1/probe --entrypoint python \
    "${api_image}" -c 'from backend.app.services.moderation_ledger import replay_takedown_ledger' > /dev/null 2>&1 \
    || die "${api_image} has no ledger replay (its backend predates Backend's BE-14): restore.sh would refuse it. Stop here; nothing was changed (runbook, \"Before you start\")"
  say "${api_image}: has the ledger replay"
  if [ "${check}" = yes ]; then
    say "check passed; nothing was changed. Next: the runbook's step 5"
    return 0
  fi

  [ -t 0 ] || die "restore needs a terminal: restore.sh asks you to type the confirmation"
  take_lock
  make_root "${tag}"
  bash "${ROOT}/devops/backup/restore.sh" -p "${PROJECT}" --into-main \
    -r "${DIR}/restore/report-$(date -u +%Y%m%dT%H%M%SZ)" "$@" "${dir}" || rc=$?
  release_lock
  case "${rc}" in
    0) say "restored, and the ledger replayed: redeploy ${tag} to start everything again (runbook, step 7)" ;;
    4) say "restored, but the ledger replay did not succeed: keep api and the workers stopped (runbook, step 7)" ;;
    *) say "restore.sh exited ${rc}: see its output above" ;;
  esac
  return "${rc}"
}

# ---------------------------------------------------------------- status (root, from the deploy document)

# ago <unix seconds>: "12 min ago", "5 h ago", "3 days ago".
ago() {
  local s=$(($(date +%s) - $1))
  if [ "${s}" -lt 3600 ]; then echo "$((s / 60)) min ago"
  elif [ "${s}" -lt 172800 ]; then echo "$((s / 3600)) h ago"
  else echo "$((s / 86400)) days ago"; fi
}

# The last journal line of the backup service matching a pattern, as "<unix seconds> <message>". The journal is
# kept across reboots (/var/log/journal), unlike systemd's own last result, which a stop and start forgets.
last_logged() {
  journalctl -u skillforge-backup.service -o short-unix --no-pager -q 2> /dev/null \
    | grep -E "$1" | tail -n 1 | sed -E 's/^([0-9]+)(\.[0-9]+)? [^ ]+ [^ ]+: /\1 /' || true
}

cmd_status() {
  local enabled next started result code state put put_at err err_at daily newest
  if ! systemctl cat skillforge-backup.timer > /dev/null 2>&1; then
    echo "backup: NO TIMER on this host: there are no scheduled backups (the deploy document installs it)"
    return 0
  fi
  enabled="$(systemctl is-enabled skillforge-backup.timer 2> /dev/null || true)"
  next="$(systemctl show skillforge-backup.timer --property NextElapseUSecRealtime --value 2> /dev/null || true)"
  echo "backup: timer ${enabled:-unknown}, next run ${next:-not scheduled}"

  # Since the last boot only.
  started="$(systemctl show skillforge-backup.service --property ExecMainStartTimestamp --value --timestamp=unix 2> /dev/null || true)"
  state="$(systemctl show skillforge-backup.service --property ActiveState --value 2> /dev/null || true)"
  if [ "${state}" = activating ]; then
    echo "backup: running now (started $(ago "${started#@}"))"
  elif [[ "${started}" =~ ^@[0-9]+$ ]]; then
    result="$(systemctl show skillforge-backup.service --property Result --value 2> /dev/null || true)"
    code="$(systemctl show skillforge-backup.service --property ExecMainStatus --value 2> /dev/null || true)"
    if [ "${result}" = success ]; then
      echo "backup: last run $(date -u -d "${started}" '+%F %T UTC') ($(ago "${started#@}")): ok"
    else
      echo "backup: last run $(date -u -d "${started}" '+%F %T UTC') ($(ago "${started#@}")): FAILED (${result:-unknown}, exit ${code:-?})"
    fi
  else
    echo "backup: no run since the host last started"
  fi

  put="$(last_logged 'skillforge-backup: put s3://')"
  if [ -n "${put}" ]; then
    put_at="${put%% *}"
    echo "backup: last upload $(printf '%s' "${put#* }" | sed -E 's/^skillforge-backup: put //; s/ \(.*//') $(ago "${put_at}")"
  else
    put_at=0
    echo "backup: last upload: none in the journal"
  fi
  # Our own or backup.sh's "ERROR:" line says why; systemd's own line only when a run failed without one.
  err="$(last_logged 'ERROR:')"
  if [ -z "${err}" ] || [ "${err%% *}" -le "${put_at}" ]; then
    err="$(last_logged 'skillforge-backup.service: Failed with result')"
  fi
  if [ -n "${err}" ] && [ "${err%% *}" -gt "${put_at}" ]; then
    err_at="${err%% *}"
    echo "backup: last error $(ago "${err_at}"), after the last upload: ${err#* }"
  fi

  daily="$(getent passwd "${USER_NAME}" | cut -d: -f6 || true)/skillforge/daily-backups"
  # || true: before the first backup the folder doesn't exist, and find's failure must not end the status.
  newest="$(find "${daily}" -maxdepth 1 -name 'staging-*.tar.gz' 2> /dev/null | LC_ALL=C sort | tail -n 1 || true)"
  if [ -n "${newest}" ]; then
    echo "backup: newest archive on the host: daily/${newest##*/} ($(du -h "${newest}" | cut -f1), $(ago "$(stat -c %Y "${newest}")"))"
  else
    echo "backup: newest archive on the host: none"
  fi

  if [ "${put_at}" -eq 0 ] || [ $(($(date +%s) - put_at)) -gt "${STALE_AFTER}" ]; then
    echo "backup: WARNING: no upload in the last $((STALE_AFTER / 3600)) hours (journalctl -u skillforge-backup; devops/runbooks/staging-restore.md)"
  fi
  purge_status
}

# The storage purge's timer and its last run (since the last boot), as `purge:` lines.
purge_status() {
  local enabled next started result code
  if ! systemctl cat skillforge-storage-purge.timer > /dev/null 2>&1; then
    echo "purge: NO TIMER on this host: queued files are not retried (the deploy document installs it)"
    return 0
  fi
  enabled="$(systemctl is-enabled skillforge-storage-purge.timer 2> /dev/null || true)"
  next="$(systemctl show skillforge-storage-purge.timer --property NextElapseUSecRealtime --value 2> /dev/null || true)"
  echo "purge: timer ${enabled:-unknown}, next run ${next:-not scheduled}"
  started="$(systemctl show skillforge-storage-purge.service --property ExecMainStartTimestamp --value --timestamp=unix 2> /dev/null || true)"
  if [[ "${started}" =~ ^@[0-9]+$ ]]; then
    result="$(systemctl show skillforge-storage-purge.service --property Result --value 2> /dev/null || true)"
    code="$(systemctl show skillforge-storage-purge.service --property ExecMainStatus --value 2> /dev/null || true)"
    if [ "${result}" = success ]; then
      echo "purge: last run $(date -u -d "${started}" '+%F %T UTC') ($(ago "${started#@}")): ok"
    else
      echo "purge: last run $(date -u -d "${started}" '+%F %T UTC') ($(ago "${started#@}")): FAILED (${result:-unknown}, exit ${code:-?}; journalctl -u skillforge-storage-purge)"
    fi
  else
    echo "purge: no run since the host last started"
  fi
}

# ---------------------------------------------------------------- compose (skillforge)

# run_compose <tag> ARGS...: docker compose on that release, as deploy.sh runs it. DIR must be set (as_skillforge).
run_compose() {
  local tag="$1" rel
  local -a files
  shift
  rel="${DIR}/releases/${tag}"
  compose_env "${tag}"
  files=(-f "${rel}/compose.yaml" -f "${rel}/devops/deploy/compose.production.yaml")
  if [ -f "${rel}/devops/monitoring/compose.monitoring.yaml" ]; then
    files+=(-f "${rel}/devops/monitoring/compose.monitoring.yaml")
  fi
  docker compose --project-name "${PROJECT}" --project-directory "${rel}" --env-file "${DIR}/production.env" \
    "${files[@]}" --profile production "$@"
}

cmd_compose() {
  local tag
  as_skillforge compose
  tag="$(current_tag)"
  [ -n "${tag}" ] || die "nothing is deployed here"
  run_compose "${tag}" "$@"
}

# ---------------------------------------------------------------- purge (skillforge, from the purge timer)

# Backend's `python -m backend.app.services.storage_purge` (P2-6) in the running api container: it removes the
# package objects and artifact folders that project and account deletes queued and the API could not remove at
# once. Exit 0: all due files removed (or nothing to do). Exit 1: some failed; they stay queued for the next run.
# It never takes deploy.sh's lock (a deploy that found it would be refused): while a deploy or a backup holds it,
# this run is skipped.
cmd_purge() {
  local tag rc=0
  as_skillforge purge
  tag="$(current_tag)"
  if [ -z "${tag}" ]; then
    say "nothing is deployed here yet: nothing to purge"
    return 0
  fi
  if [ -d "${DIR}/state/lock" ]; then
    say "a deploy or a backup holds ${DIR}/state/lock: purge skipped, the next run tries again"
    return 0
  fi
  if [ -z "$(run_compose "${tag}" ps --status running --quiet api 2> /dev/null)" ]; then
    die "api of ${tag} is not running: nothing purged"
  fi
  if ! run_compose "${tag}" exec -T api python -c 'import backend.app.services.storage_purge' > /dev/null 2>&1; then
    say "${tag}'s Backend has no storage purge (it predates P2-6): nothing to do"
    return 0
  fi
  run_compose "${tag}" exec -T api python -m backend.app.services.storage_purge || rc=$?
  case "${rc}" in
    0) say "purge: done (${tag})" ;;
    1) say "ERROR: some queued files could not be removed; they stay queued for the next run" ;;
    *) say "ERROR: the storage purge exited ${rc}" ;;
  esac
  return "${rc}"
}

case "${1:-}" in
  install) shift && cmd_install "$@" ;;
  run) shift && cmd_run "$@" ;;
  restore) shift && cmd_restore "$@" ;;
  compose) shift && cmd_compose "$@" ;;
  status) shift && cmd_status ;;
  purge) shift && cmd_purge ;;
  *) sed -n '2,15p' "$0" >&2 && exit 2 ;;
esac

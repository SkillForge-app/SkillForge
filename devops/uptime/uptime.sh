#!/usr/bin/env bash
# The uptime check of the demo/production environment (OPS-16): the AWS staging host (devops/aws). Run by
# .github/workflows/uptime.yml every 15 minutes; the guide is docs/devops/production.md, "Uptime check".
#
#   uptime.sh probe              both checks, with retries. One line per check; exit 0 up, 1 down
#   uptime.sh previous           the result of the last finished run of uptime.yml on this branch whose
#                                "Staging is up" step ran: up, down, or unknown (needs gh and GH_TOKEN)
#   uptime.sh notify down|up FILE
#                                one Telegram message to the on-call group, with FILE (probe's output) as the detail
#
# The checks:
#   web    UPTIME_WEB_URL answers 200 over valid TLS (curl verifies the chain, the name and the dates), following
#          at most 3 redirects, HTTPS only
#   files  UPTIME_FILES_URL answers 404 on / over valid TLS: the files host serves only presigned package downloads,
#          so anything else on / means its lock-down is gone (or something else answers there)
#
# Environment:
#   UPTIME_WEB_URL, UPTIME_FILES_URL   required for probe
#   UPTIME_ATTEMPTS                    tries per check (default 3)
#   UPTIME_RETRY_DELAY                 seconds between tries (default 30)
#   ONCALL_TELEGRAM_BOT_TOKEN, ONCALL_TELEGRAM_CHAT_ID
#                                      OPS-10's on-call bot (devops/monitoring.md). Without them, notify warns and
#                                      sends nothing (exit 0)
#   TELEGRAM_API                       default https://api.telegram.org (tests point it elsewhere)
#   GITHUB_REPOSITORY, GITHUB_RUN_ID, GITHUB_REF_NAME, GITHUB_SERVER_URL   set by Actions
#
# Exit codes: 0 done (probe: up), 1 probe: down / notify: Telegram refused or unreachable, 2 usage.
set -euo pipefail

ATTEMPTS="${UPTIME_ATTEMPTS:-3}"
DELAY="${UPTIME_RETRY_DELAY:-30}"
TELEGRAM_API="${TELEGRAM_API:-https://api.telegram.org}"
# The job and step whose result is the state (uptime.yml); tests point them at another workflow.
WORKFLOW_FILE="${UPTIME_WORKFLOW:-uptime.yml}"
JOB_NAME="${UPTIME_JOB:-uptime}"
STEP_NAME="${UPTIME_STEP:-Staging is up}"

usage() {
  sed -n '4,9p' "$0" | sed 's/^# \{0,1\}//' >&2
  exit 2
}

# check <name> <url> <expected status> <follow redirects: 0|1>
check() {
  local name="$1" url="$2" want="$3" follow="$4" attempt rc code last err
  local -a opts=(--silent --show-error --output /dev/null --write-out '%{http_code}' --max-time 20
    --connect-timeout 10 --proto '=https')
  if [ "${follow}" = 1 ]; then opts+=(--location --max-redirs 3 --proto-redir '=https'); fi
  err="$(mktemp)"
  for attempt in $(seq 1 "${ATTEMPTS}"); do
    rc=0
    code="$(curl "${opts[@]}" "${url}" 2> "${err}")" || rc=$?
    if [ "${rc}" = 0 ] && [ "${code}" = "${want}" ]; then
      echo "ok   ${name}: ${url} answered ${code} over valid TLS (try ${attempt})"
      rm -f "${err}"
      return 0
    fi
    if [ "${rc}" != 0 ]; then
      # 60: certificate not trusted, expired or for another name; 35: TLS handshake; 6: DNS; 7: refused; 28: timeout
      last="curl exit ${rc}: $(tr -d '\r' < "${err}" | head -n 1 | cut -c 1-200)"
    else
      last="HTTP ${code}, expected ${want}"
    fi
    if [ "${attempt}" -lt "${ATTEMPTS}" ]; then sleep "${DELAY}"; fi
  done
  rm -f "${err}"
  echo "FAIL ${name}: ${url}: ${last} (tries: ${ATTEMPTS}, ${DELAY} s apart)"
  return 1
}

cmd_probe() {
  : "${UPTIME_WEB_URL:?UPTIME_WEB_URL is not set}"
  : "${UPTIME_FILES_URL:?UPTIME_FILES_URL is not set}"
  local status=0
  check web "${UPTIME_WEB_URL}" 200 1 || status=1
  check files "${UPTIME_FILES_URL}" 404 0 || status=1
  return "${status}"
}

cmd_previous() {
  : "${GITHUB_REPOSITORY:?}" "${GITHUB_RUN_ID:?}" "${GITHUB_REF_NAME:?}"
  local ids id conclusion
  # Newest first. A run that is still going, this one included, is not "completed".
  if ! ids="$(gh api "repos/${GITHUB_REPOSITORY}/actions/workflows/${WORKFLOW_FILE}/runs?branch=${GITHUB_REF_NAME}&status=completed&per_page=30" \
    --jq ".workflow_runs[] | select(.id != ${GITHUB_RUN_ID}) | .id")"; then
    echo "::warning::could not list the earlier runs; treating the previous result as unknown" >&2
    echo unknown
    return 0
  fi
  for id in ${ids}; do
    conclusion="$(gh api "repos/${GITHUB_REPOSITORY}/actions/runs/${id}/jobs?filter=latest" \
      --jq ".jobs[] | select(.name == \"${JOB_NAME}\") | .steps[] | select(.name == \"${STEP_NAME}\") | .conclusion" \
      2> /dev/null || true)"
    # Skipped (the check was off, or the message before it failed) and cancelled runs say nothing: look further back.
    case "${conclusion}" in
      success) echo "up (run ${id})" >&2; echo up; return 0 ;;
      failure) echo "down (run ${id})" >&2; echo down; return 0 ;;
    esac
  done
  echo unknown
}

html_escape() { sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }

cmd_notify() {
  local state="$1" file="$2" text detail run_url title attempt code body
  case "${state}" in down | up) ;; *) usage ;; esac
  [ -f "${file}" ] || { echo "notify: no file ${file}" >&2; exit 2; }
  if [ -z "${ONCALL_TELEGRAM_BOT_TOKEN:-}" ] || [ -z "${ONCALL_TELEGRAM_CHAT_ID:-}" ]; then
    echo "::warning::ONCALL_TELEGRAM_BOT_TOKEN or ONCALL_TELEGRAM_CHAT_ID is not a repository secret: no message sent (docs/devops/production.md, Uptime check)"
    return 0
  fi
  detail="$(html_escape < "${file}")"
  run_url="${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-SkillForge-app/SkillForge}/actions/runs/${GITHUB_RUN_ID:-0}"
  case "${state}" in
    down)
      title="[PAGE] <b>StagingDown</b>"
      text="${title}
• The demo/production site failed its uptime check:
<pre>${detail}</pre>
Run: <a href=\"${run_url}\">${run_url}</a>
Runbook: <a href=\"https://github.com/SkillForge-app/SkillForge/blob/main/docs/devops/production.md#when-the-uptime-check-fails\">docs/devops/production.md#when-the-uptime-check-fails</a>
One message per outage; the next one says it recovered. · SkillForge uptime" ;;
    up)
      title="[RESOLVED] <b>StagingDown</b>"
      text="${title}
• The demo/production site passes its uptime check again:
<pre>${detail}</pre>
Run: <a href=\"${run_url}\">${run_url}</a> · SkillForge uptime" ;;
  esac
  body="$(mktemp)"
  for attempt in 1 2 3; do
    # The token goes to curl on stdin (-K -), never on its command line.
    code="$(printf 'url = "%s/bot%s/sendMessage"\n' "${TELEGRAM_API}" "${ONCALL_TELEGRAM_BOT_TOKEN}" \
      | curl --silent --show-error --max-time 20 --output "${body}" --write-out '%{http_code}' -K - \
        --form-string "chat_id=${ONCALL_TELEGRAM_CHAT_ID}" --form-string parse_mode=HTML \
        --form-string disable_web_page_preview=true --form-string "text=${text}" 2>&1)" || true
    if [ "${code}" = 200 ]; then
      echo "sent: ${title}" | sed 's/<[^>]*>//g'
      rm -f "${body}"
      return 0
    fi
    # Telegram's error body names the problem (wrong chat id, bot removed from the group, ...); it holds no token.
    echo "::warning::Telegram try ${attempt}: ${code} $(head -c 300 "${body}" 2> /dev/null || true)"
    sleep 5
  done
  rm -f "${body}"
  echo "::error::the ${state} message was not delivered; the next run sends it again"
  return 1
}

case "${1:-}" in
  probe) cmd_probe ;;
  previous) cmd_previous ;;
  notify) [ "$#" = 3 ] || usage; cmd_notify "$2" "$3" ;;
  *) usage ;;
esac

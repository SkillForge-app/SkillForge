#!/usr/bin/env bash
# Integration day (9 Dec 2026), one command (OPS-03): every department's code in one stack, in a
# codespace or on a laptop (Docker + Git Bash). Guide: devops/compose.md, "Integration day".
#
#   bash devops/compose/integration-day.sh [up]            # build, start everything, then the end-to-end check
#   bash devops/compose/integration-day.sh check [--kill]  # the check again (--kill: the crash tests, ~7 min)
#   bash devops/compose/integration-day.sh status          # the health table and the URLs
#   bash devops/compose/integration-day.sh logs [svc...]   # recent logs (TAIL=200)
#   bash devops/compose/integration-day.sh stop            # stop, keep the data
#   bash devops/compose/integration-day.sh reset           # delete containers AND volumes (asks first)
#
# It is devops/demo/demo.sh with three things set:
#   - the object store on (DEMO_STORAGE=1): compiled packages are uploaded, and downloadable;
#   - fake LLM mode, unless you set DEMO_LLM_MODE=auto or live (live spends money on the key);
#   - backend/ and frontend/ at the commits releases pin (devops/release/sources.env).
# Settings, all optional, from your shell:
#   SOURCES=pinned (default) | heads     heads: the Backend and Frontend branch heads instead
#   DEMO_BACKEND_REF, DEMO_FRONTEND_REF  one branch or full SHA; wins over SOURCES for that folder
#   DEMO_LLM_MODE=fake (default here) | auto | live
#   DEMO_MONITORING=1                    monitoring too (devops/monitoring.md)
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
cd "${ROOT}"

say() { printf 'integration-day: %s\n' "$*"; }
die() { printf 'integration-day: ERROR: %s\n' "$*" >&2; exit 1; }

export DEMO_STORAGE=1
export DEMO_LLM_MODE="${DEMO_LLM_MODE:-fake}"

case "${SOURCES:-pinned}" in
  pinned)
    # DEMO_BACKEND_REF=<sha> and DEMO_FRONTEND_REF=<sha>, checked by sources.sh; a ref already set
    # in the shell wins.
    while IFS='=' read -r name value; do
      if [ -z "${!name:-}" ]; then
        export "${name}=${value}"
      fi
    done < <(bash devops/release/sources.sh)
    ;;
  heads) ;;  # devops/demo/fetch-sources.sh's defaults: the Backend and Frontend branches
  *) die "SOURCES must be pinned or heads (got '${SOURCES}')" ;;
esac

command="${1:-up}"
[ "$#" = 0 ] || shift
case "${command}" in
  up)
    say "backend/ ${DEMO_BACKEND_REF:-Backend}, frontend/ ${DEMO_FRONTEND_REF:-Frontend}; LLM mode ${DEMO_LLM_MODE}; object store on"
    bash devops/demo/demo.sh up
    say "the stack is up; now the end-to-end check (about a minute)"
    bash devops/demo/demo.sh verify
    ;;
  check) bash devops/demo/demo.sh verify "$@" ;;
  status | logs | stop | reset | prepare) bash devops/demo/demo.sh "${command}" "$@" ;;
  -h | --help | help) sed -n '2,20p' "$0" ;;
  *) die "unknown command '${command}' (up, check, status, logs, stop, reset)" ;;
esac

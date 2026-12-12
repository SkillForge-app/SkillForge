#!/usr/bin/env bash
# Prints the pinned backend/ and frontend/ commits of devops/release/sources.env as the settings
# devops/demo/fetch-sources.sh reads (OPS-15, devops/release.md). The file is parsed, never sourced, and
# each value must be a full 40-character commit SHA.
#   bash devops/release/sources.sh >> "$GITHUB_ENV"          # the release workflow
#   export $(bash devops/release/sources.sh)                  # locally, before devops/demo/demo.sh
set -euo pipefail

FILE="${1:-$(git rev-parse --show-toplevel)/devops/release/sources.env}"
[ -f "${FILE}" ] || { echo "sources: ERROR: ${FILE} not found" >&2; exit 1; }

value() {
  local name="$1" found
  found="$(grep -E "^${name}=" "${FILE}" | tr -d '\r' || true)"
  [ "$(printf '%s\n' "${found}" | grep -c .)" = 1 ] \
    || { echo "sources: ERROR: ${FILE} needs exactly one ${name}= line" >&2; exit 1; }
  found="${found#*=}"
  [[ "${found}" =~ ^[0-9a-f]{40}$ ]] \
    || { echo "sources: ERROR: ${name} must be a full 40-character commit SHA, not '${found}'" >&2; exit 1; }
  printf '%s\n' "${found}"
}

backend="$(value RELEASE_BACKEND_REF)"
frontend="$(value RELEASE_FRONTEND_REF)"
echo "DEMO_BACKEND_REF=${backend}"
echo "DEMO_FRONTEND_REF=${frontend}"

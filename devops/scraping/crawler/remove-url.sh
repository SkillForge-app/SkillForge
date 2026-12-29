#!/bin/sh
# DE-13's "remove this URL" (python -m skillforge_data.takedown), for the `remove-url` service (OPS-09). Run through
# entrypoint.sh, which sets DATABASE_URL from the crawler role's secret. The deny-list and the audit file are on the
# named volume `scraping-deny-list`, which this service alone mounts read-write; `crawler` and `crawler-schedule`
# read the same file (SKILLFORGE_DENY_LIST), read-only.
#
#   docker compose -f compose.yaml -f compose.scraping.yaml run --rm remove-url 'https://example.org/page'          # dry run
#   docker compose -f compose.yaml -f compose.scraping.yaml run --rm remove-url 'https://example.org/page' --apply  # remove
#
# Arguments go to DE's command unchanged (see data/docs/remove-url.md): the URL, --apply, --accept-copies.
set -eu
: "${SKILLFORGE_DENY_LIST:?remove-url: SKILLFORGE_DENY_LIST is not set (compose.scraping.yaml)}"
: "${SKILLFORGE_REMOVE_URL_AUDIT:?remove-url: SKILLFORGE_REMOVE_URL_AUDIT is not set (compose.scraping.yaml)}"
exec python -m skillforge_data.takedown --deny-list "${SKILLFORGE_DENY_LIST}" --audit "${SKILLFORGE_REMOVE_URL_AUDIT}" "$@"

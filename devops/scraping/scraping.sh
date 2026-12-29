#!/usr/bin/env bash
# The scraping network (OPS-09): Data Engineering's crawler, isolated. Run from anywhere; works on the repo root.
#
#   bash devops/scraping/scraping.sh secrets [--rotate]   make the crawler's 3 secret files (once)
#   bash devops/scraping/scraping.sh up                   build and start the scraping services (+ postgres, objectstore)
#   bash devops/scraping/scraping.sh check                the isolation checks -> devops/scraping/out/check/
#   bash devops/scraping/scraping.sh down                 stop and remove the scraping services only
#
# Removing a URL (DE-13) is not a subcommand here: docker compose -f compose.yaml -f compose.scraping.yaml run --rm
# remove-url '<url>' [--apply] (devops/scraping/README.md, "Removing a URL").
#
# Needs bash, Docker with compose v2, python3 (or python) on the host, and .env (cp .env.example .env).
# On Windows, Git Bash. COMPOSE_PROJECT_NAME, if set, picks the compose project (default: compose.yaml's `name`).
# What is isolated and why: devops/scraping/README.md.
set -euo pipefail

# Everything below uses paths relative to the repo root: Git Bash's /c/... form would reach docker and a Windows
# python unconverted (path conversion is off, see below).
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
HERE=devops/scraping
SECRETS="${SCRAPING_SECRETS_DIR:-./devops/scraping/.secrets}"
OUT="${HERE}/out/check"
PROJECT="${COMPOSE_PROJECT_NAME:-skillforge}"
# Git Bash would turn /opt/... arguments into Windows paths before docker sees them.
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
export SCRAPING_SECRETS_DIR="${SECRETS}"

log() { printf 'scraping: %s\n' "$*" >&2; }
die() { log "$*"; exit 1; }

py() {
  if command -v python3 > /dev/null 2>&1 && python3 -c 'import sys' > /dev/null 2>&1; then
    python3 "$@"
  else
    python "$@"
  fi
}

compose() {
  docker compose -p "${PROJECT}" -f compose.yaml -f compose.scraping.yaml "$@"
}

# ------------------------------------------------------------------ secrets
# Three files, letters and digits only: the role's password (48 hex), the S3 access key (20) and secret (40).
# The folder is the user's alone (0700); the files are 0644 so the containers' uid 10001 can read them on a Linux
# host (compose bind-mounts them as they are). Existing files are kept unless --rotate is given.
cmd_secrets() {
  local rotate="${1:-}"
  mkdir -p "${SECRETS}"
  chmod 700 "${SECRETS}"
  local name value
  for name in scraping_db_password scraping_s3_access_key scraping_s3_secret_key; do
    if [ -s "${SECRETS}/${name}" ] && [ "${rotate}" != "--rotate" ]; then
      log "${name}: kept"
      continue
    fi
    case "${name}" in
      scraping_db_password) value="$(py -c 'import secrets; print(secrets.token_hex(24))')" ;;
      scraping_s3_access_key) value="$(py -c 'import secrets, string; a = string.ascii_uppercase + string.digits; print("SFCRAWL" + "".join(secrets.choice(a) for _ in range(13)))')" ;;
      scraping_s3_secret_key) value="$(py -c 'import secrets; print(secrets.token_hex(20))')" ;;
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
  for name in scraping_db_password scraping_s3_access_key scraping_s3_secret_key; do
    [ -s "${SECRETS}/${name}" ] || die "${SECRETS}/${name} is missing: run 'bash devops/scraping/scraping.sh secrets' first"
  done
  [ -f .env ] || die ".env is missing: cp .env.example .env (repo root)"
}

# ------------------------------------------------------------------ up / down
wait_for() {
  # wait_for <service> <healthy|exited0> <seconds>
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
  compose --profile objectstore --profile scraping up -d --build
  wait_for scraping-db-init exited0 180
  wait_for scraping-s3-init exited0 180
  wait_for crawler exited0 180
  wait_for crawler-schedule healthy 180
  log "up: the crawler's readiness check passed; crawler-schedule is healthy"
  compose logs --no-color crawler >&2
}

cmd_down() {
  compose --profile scraping --profile scraping-check --profile scraping-remove-url rm -s -f \
    crawler crawler-schedule remove-url scraping-proxy scraping-s3-relay scraping-db-init scraping-s3-init \
    scraping-peer-probe scraping-api-standin
  log "down: the scraping services are removed (postgres, objectstore and the networks stay; 'docker compose down' removes them)"
}

# ------------------------------------------------------------------ check
PROBE_DB=skillforge_ops09_grants
PROBE_DIR=/var/lib/skillforge/deny/ops09-check

owner_psql() {
  compose exec -T postgres psql -X -q -v ON_ERROR_STOP=1 -U skillforge "$@"
}

drop_probe_db() {
  owner_psql -d postgres -c "DROP DATABASE IF EXISTS ${PROBE_DB} WITH (FORCE)" > /dev/null 2>&1 || true
}

# A throwaway database with DE's schema (data/db/, as on a first start), DE's four quarantine tables (stand-ins: only
# the names matter) and one unlisted "future" table, each already granted to the crawler as an older db-init.sh (every
# table in knowledge) or a person could have done; also CREATE on public. Then scraping-db-init runs on it, and the
# crawler must have nothing on those five tables and only USAGE on public. The project database is not touched.
check_grants() {
  local n rc=0
  drop_probe_db
  owner_psql -d postgres -c "CREATE DATABASE ${PROBE_DB}" > /dev/null
  cat data/db/init/*.sql data/db/schema-draft.sql data/db/knowledge_views.sql | owner_psql -d "${PROBE_DB}" -f - \
    > "${OUT}/grants-schema.log" 2>&1 || { log "  loading DE's schema into ${PROBE_DB} failed"; drop_probe_db; return 1; }
  owner_psql -d "${PROBE_DB}" > /dev/null <<'SQL'
CREATE TABLE knowledge.quarantine_blocks (ops09 int);
CREATE TABLE knowledge.quarantine_reviews (ops09 int);
CREATE TABLE knowledge.chunk_quarantine (ops09 int);
CREATE TABLE knowledge.quarantine_findings (ops09 int);
CREATE TABLE knowledge.ops09_future_table (ops09 int);
GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA knowledge TO skillforge_crawler;
GRANT UPDATE (ops09) ON knowledge.quarantine_reviews TO skillforge_crawler;
GRANT CREATE ON SCHEMA public TO skillforge_crawler;
SQL
  compose run --rm --no-deps -T -e PGDATABASE="${PROBE_DB}" scraping-db-init > "${OUT}/grants-db-init.log" 2>&1 || rc=1
  compose run --rm --no-deps -T -e SCRAPING_DB_NAME="${PROBE_DB}" crawler python /opt/scraping/isolation_check.py --grants \
    > "${OUT}/grants.jsonl" 2> "${OUT}/grants.stderr" || true
  drop_probe_db
  n="$(summary_of "${OUT}/grants.jsonl")"
  log "  grants probe: scraping-db-init exit ${rc}, ${n:-no summary (crashed)} failed"
  [ "${rc}" = 0 ] && [ "${n}" = 0 ]
}

# remove-url writes a probe deny-list (a folder of its own on the real volume, removed afterwards: the real deny-list
# is never written by a check). The crawler then refuses that URL without requesting it, and a public URL goes through
# DE's Crawler with AI's normalise_url. The crawler and crawler-schedule see the real deny-list read-only.
check_deny() {
  local n ok=0 removed=https://ops09-check.example/removed-page
  compose exec -T crawler-schedule python /opt/scraping/isolation_check.py --deny \
    > "${OUT}/deny-schedule.jsonl" 2> "${OUT}/deny-schedule.stderr" || true
  n="$(summary_of "${OUT}/deny-schedule.jsonl")"
  log "  inside crawler-schedule: ${n:-no summary (crashed)} failed"
  [ "${n}" = 0 ] || ok=1

  if ! compose run --rm --no-deps -T --entrypoint sh remove-url -c "rm -rf ${PROBE_DIR} && mkdir ${PROBE_DIR}" \
       > "${OUT}/remove-url-setup.log" 2>&1; then
    log "  making the probe folder on the deny-list volume (as remove-url): FAILED (${OUT}/remove-url-setup.log)"
    return 1
  fi
  if compose run --rm --no-deps -T -e SKILLFORGE_DENY_LIST="${PROBE_DIR}/deny-list.txt" \
       -e SKILLFORGE_REMOVE_URL_AUDIT="${PROBE_DIR}/audit.jsonl" remove-url "${removed}/?utm_source=ops09" --apply \
       > "${OUT}/remove-url.log" 2>&1 \
     && [ "$(compose run --rm --no-deps -T --entrypoint sh remove-url -c "wc -l < ${PROBE_DIR}/deny-list.txt" | tr -d '\r ')" = 1 ]; then
    log "  remove-url --apply wrote 1 line to a deny-list on the volume: ok"
  else
    log "  remove-url --apply: FAILED (${OUT}/remove-url.log)"
    ok=1
  fi
  # The crawler, with the same tool: its read-only mount stops it before anything is changed.
  # shellcheck disable=SC2016 # $1 and $SKILLFORGE_DENY_LIST expand inside the container
  if compose run --rm --no-deps -T crawler sh -c 'python -m skillforge_data.takedown "$1" --deny-list "$SKILLFORGE_DENY_LIST" --audit /var/lib/skillforge/deny/ops09-audit.jsonl --apply' \
       sh "${removed}" > "${OUT}/remove-url-from-crawler.log" 2>&1; then
    log "  the crawler could run remove-url --apply: FAILED"
    ok=1
  elif grep -q 'Read-only file system' "${OUT}/remove-url-from-crawler.log"; then
    log "  the crawler cannot write the deny-list (read-only file system): ok"
  else
    log "  remove-url from the crawler failed, but not on the read-only mount: FAILED (${OUT}/remove-url-from-crawler.log)"
    ok=1
  fi
  compose run --rm --no-deps -T -e SKILLFORGE_DENY_LIST="${PROBE_DIR}/deny-list.txt" crawler \
    python /opt/scraping/isolation_check.py --crawl "${removed}" --expect-blocked \
    > "${OUT}/crawl-blocked.jsonl" 2> "${OUT}/crawl-blocked.stderr" || true
  n="$(summary_of "${OUT}/crawl-blocked.jsonl")"
  log "  a removed URL is not requested: ${n:-no summary (crashed)} failed"
  [ "${n}" = 0 ] || ok=1
  if ! compose run --rm --no-deps -T --entrypoint sh remove-url -c "rm -rf ${PROBE_DIR}" > /dev/null 2>&1; then
    log "  removing the probe folder ${PROBE_DIR} from the deny-list volume: FAILED"
    ok=1
  fi

  compose run --rm --no-deps -T crawler python /opt/scraping/isolation_check.py --crawl https://example.com/ \
    > "${OUT}/crawl.jsonl" 2> "${OUT}/crawl.stderr" || true
  n="$(summary_of "${OUT}/crawl.jsonl")"
  log "  a crawl of https://example.com/ (AI's normalise_url, rolled back): ${n:-no summary (crashed)} failed"
  [ "${n}" = 0 ] || ok=1
  return "${ok}"
}

summary_of() {
  # failed count from a JSON-lines file's summary line ("" if there is none)
  py -c 'import json, sys
lines = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.startswith("{")]
s = [l for l in lines if l.get("summary")]
print(s[-1]["failed"] if s else "")' "$1"
}

cmd_check() {
  need_secrets
  rm -rf "${OUT}"
  mkdir -p "${OUT}"
  local failures=0 targets n

  compose --profile scraping-check up -d --no-deps scraping-api-standin
  sleep 2

  log "check 1/7: from inside the crawler"
  targets="$(py "${HERE}/checks/inspect_check.py" targets --project "${PROJECT}" --side crawler)"
  printf '%s\n' "${targets}" > "${OUT}/targets-crawler.json"
  compose run --rm --no-deps -T crawler python /opt/scraping/isolation_check.py --crawler --targets "${targets}" \
    > "${OUT}/crawler.jsonl" 2> "${OUT}/crawler.stderr" || true
  n="$(summary_of "${OUT}/crawler.jsonl")"
  log "  crawler: ${n:-no summary (crashed)} failed"
  [ "${n}" = 0 ] || failures=$((failures + 1))

  log "check 2/7: from compose.yaml's default network (the API's)"
  targets="$(py "${HERE}/checks/inspect_check.py" targets --project "${PROJECT}" --side peer)"
  printf '%s\n' "${targets}" > "${OUT}/targets-peer.json"
  compose --profile scraping-check run --rm --no-deps -T scraping-peer-probe --targets "${targets}" \
    > "${OUT}/peer.jsonl" 2> "${OUT}/peer.stderr" || true
  n="$(summary_of "${OUT}/peer.jsonl")"
  log "  default-network probe: ${n:-no summary (crashed)} failed"
  [ "${n}" = 0 ] || failures=$((failures + 1))
  local api
  api="$(compose ps -q api 2> /dev/null | head -n 1 || true)"
  if [ -n "${api}" ] && [ "$(docker inspect -f '{{.State.Running}}' "${api}")" = true ]; then
    docker exec -i "${api}" python - --peer --targets "${targets}" < "${HERE}/checks/isolation_check.py" \
      > "${OUT}/peer-api.jsonl" 2> "${OUT}/peer-api.stderr" || true
    n="$(summary_of "${OUT}/peer-api.jsonl")"
    log "  inside the api container: ${n:-no summary (crashed)} failed"
    [ "${n}" = 0 ] || failures=$((failures + 1))
  else
    log "  the api service is not running: checked from the default network only (start it with --profile api to add it)"
  fi

  log "check 3/7: DE-14's daily jobs, once each, as scheduled (retention dry run; checks read-only)"
  if compose run --rm --no-deps -T crawler-schedule python /opt/scraping/schedule.py --once \
       > "${OUT}/schedule-once.log" 2>&1 \
     && grep -q '"step": "retention"' "${OUT}/schedule-once.log" \
     && grep '"step": "retention"' "${OUT}/schedule-once.log" | grep -q '"mode": "dry-run"' \
     && grep '"step": "retention"' "${OUT}/schedule-once.log" | grep -q '"ok": true' \
     && ! grep -q -- '--apply' "${OUT}/schedule-once.log"; then
    log "  retention dry run: ok"
  else
    log "  retention dry run: FAILED (${OUT}/schedule-once.log)"
    failures=$((failures + 1))
  fi
  # The guard: a value other than exactly true/false must stop the scheduler before it runs anything.
  if compose run --rm --no-deps -T -e SCRAPING_RETENTION_APPLY=yes crawler-schedule python /opt/scraping/schedule.py --once \
       > "${OUT}/schedule-bad-flag.log" 2>&1; then
    log "  SCRAPING_RETENTION_APPLY=yes was accepted: FAILED"
    failures=$((failures + 1))
  elif grep -q '"step"' "${OUT}/schedule-bad-flag.log"; then
    log "  SCRAPING_RETENTION_APPLY=yes ran the job: FAILED"
    failures=$((failures + 1))
  else
    log "  SCRAPING_RETENTION_APPLY=yes is refused, nothing run: ok"
  fi

  # The monitoring checks: once, read-only. SCRAPING_RETENTION_APPLY=true on purpose: the checks must not get --apply.
  if compose run --rm --no-deps -T -e SCRAPING_RETENTION_APPLY=true crawler-schedule \
       python /opt/scraping/schedule.py --once --job checks > "${OUT}/schedule-checks.log" 2>&1 \
     && grep -q '"step": "checks"' "${OUT}/schedule-checks.log" \
     && grep '"step": "checks"' "${OUT}/schedule-checks.log" | grep -q '"ok": true' \
     && grep -q '"mode": "read-only"' "${OUT}/schedule-checks.log" \
     && ! grep -q -- '--apply' "${OUT}/schedule-checks.log"; then
    log "  monitoring checks (--checks, no --apply even with SCRAPING_RETENTION_APPLY=true): ok"
  else
    log "  monitoring checks: FAILED (${OUT}/schedule-checks.log)"
    failures=$((failures + 1))
  fi
  # The log is read into a variable, never piped into `grep -q`: grep -q stops at the first match,
  # the writer dies of SIGPIPE, and pipefail made that a false FAILED.
  local schedule_log waiting_lines
  schedule_log="$(compose logs --no-color --no-log-prefix crawler-schedule 2>&1)" || true  # keeps what was read if logs exits non-zero
  waiting_lines="$(grep -F '"what": "waiting"' <<< "${schedule_log}")" || true  # no line: empty
  if grep -qF '"job": "retention"' <<< "${waiting_lines}"; then
    log "  crawler-schedule is waiting for its next run: ok"
  else
    log "  crawler-schedule logged no 'waiting' line: FAILED"
    failures=$((failures + 1))
  fi

  log "check 4/7: the crawler's database rights on a probe database (quarantine and unlisted tables)"
  check_grants || failures=$((failures + 1))

  log "check 5/7: the deny-list: remove-url writes it, the crawler reads it, a crawl gets past URL normalisation"
  check_deny || failures=$((failures + 1))

  log "check 6/7: from the host (docker inspect, compose config, secrets in no config or log)"
  # The compose model, for the volume and remove-url checks. It holds .env's values, so it is deleted afterwards.
  compose --profile scraping --profile scraping-remove-url config --format json > "${OUT}/.compose-config.json"
  py "${HERE}/checks/inspect_check.py" verify --project "${PROJECT}" --secrets "${SECRETS}" \
    --config "${OUT}/.compose-config.json" > "${OUT}/inspect.jsonl" || true
  rm -f "${OUT}/.compose-config.json"
  n="$(summary_of "${OUT}/inspect.jsonl")"
  log "  inspect: ${n:-no summary (crashed)} failed"
  [ "${n}" = 0 ] || failures=$((failures + 1))

  log "check 7/7: the proxy's log"
  compose logs --no-color --no-log-prefix scraping-proxy > "${OUT}/proxy.log" 2>&1 || true
  log "  $(grep -c '"decision": "deny"' "${OUT}/proxy.log" || true) denied, $(grep -c '"decision": "allow"' "${OUT}/proxy.log" || true) allowed"

  compose --profile scraping-check rm -s -f scraping-api-standin > /dev/null 2>&1 || true
  py - "${OUT}" <<'PY'
import json, sys
from pathlib import Path
out = Path(sys.argv[1])
for name in ("crawler", "peer", "peer-api", "grants", "deny-schedule", "crawl", "crawl-blocked", "inspect"):
    path = out / f"{name}.jsonl"
    if not path.exists():
        continue
    lines = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.startswith("{")]
    for line in lines:
        if not line.get("summary") and not line["ok"]:
            print(f"FAILED [{name}] {line['group']}: {line['check']} -- {line['detail']}", file=sys.stderr)
PY
  if [ "${failures}" -ne 0 ]; then
    die "check: ${failures} part(s) failed; details in ${OUT}/"
  fi
  log "check: all passed; details in ${OUT}/"
}

case "${1:-}" in
  secrets) shift; cmd_secrets "$@" ;;
  up) cmd_up ;;
  check) cmd_check ;;
  down) cmd_down ;;
  *) die "usage: scraping.sh secrets [--rotate] | up | check | down" ;;
esac

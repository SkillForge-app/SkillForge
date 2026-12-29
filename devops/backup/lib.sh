#!/usr/bin/env bash
# Shared helpers for devops/backup/backup.sh, restore.sh and drill.sh (OPS-12). Sourced, not run.
# Everything goes through `docker compose -p <project>`: services by name, never by container name.
#
# The safety rules live here, so every script gets them:
#   - the main project (`skillforge`) is only ever read: pg_dump, pg_dumpall --globals-only, a READ ONLY
#     fingerprint, S3 GETs. Nothing here starts, stops, restores into or removes it, except restore.sh with
#     --into-main and a typed confirmation;
#   - a project we write to must not be the main one, and its containers may mount only their own volumes.

export MSYS_NO_PATHCONV=1   # Git Bash on Windows: don't rewrite container paths

BK_MAIN_PROJECT=skillforge
BK_DB=skillforge
BK_USER=skillforge

# The repo root, as a path docker.exe understands too (C:/... on Git Bash, /... elsewhere).
BK_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && { pwd -W 2> /dev/null || pwd; })"

bk_say() { printf '%s: %s\n' "${BK_NAME:-backup}" "$*" >&2; }
bk_die() {
  printf '%s: ERROR: %s\n' "${BK_NAME:-backup}" "$*" >&2
  exit 1
}

bk_now() { date +%s.%N; }
# Seconds since a bk_now value, one decimal.
bk_since() { awk -v a="$1" -v b="$(bk_now)" 'BEGIN { printf "%.1f", b - a }'; }
bk_stamp() { date -u +%Y%m%dt%H%M%Sz; }

bk_require_env() {
  [ -f "$BK_ROOT/.env" ] || bk_die "no .env in the repo root: cp .env.example .env"
}

# The compose files for a project:
#   main      the root compose.yaml as it is (only for the main project)
#   isolated  + compose.isolated.yaml: no published ports (a second project next to the main one)
#   scratch   + compose.scratch.yaml: also no first-start init (an empty restore target)
bk_dc() {
  local project="$1" mode="$2"
  shift 2
  local files=(-f "$BK_ROOT/compose.yaml")
  case "$mode" in
    main) [ "$project" = "$BK_MAIN_PROJECT" ] || bk_die "mode main is for the project $BK_MAIN_PROJECT only" ;;
    isolated) files+=(-f "$BK_ROOT/devops/backup/compose.isolated.yaml") ;;
    scratch) files+=(-f "$BK_ROOT/devops/backup/compose.isolated.yaml" -f "$BK_ROOT/devops/backup/compose.scratch.yaml") ;;
    *) bk_die "unknown compose mode: $mode" ;;
  esac
  docker compose -p "$project" --project-directory "$BK_ROOT" "${files[@]}" --profile objectstore "$@"
}

# main for the main project, isolated for any other (enough to find and exec into its containers).
bk_mode_for() {
  if [ "$1" = "$BK_MAIN_PROJECT" ]; then echo main; else echo isolated; fi
}

bk_valid_project() {
  [[ "$1" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || bk_die "not a valid compose project name: $1"
}

bk_not_main() {
  [ "$1" != "$BK_MAIN_PROJECT" ] || bk_die "refusing to write to the main project '$BK_MAIN_PROJECT'"
}

# 0 when the service has a running container in the project.
bk_running() {
  local id
  id="$(bk_dc "$1" "$2" ps -q --status running "$3" 2> /dev/null)" || return 1
  [ -n "$id" ]
}

# Every named volume the service's container mounts must be the project's own (<project>_...), so a project we
# write to can never have the main project's pgdata or objectdata mounted.
bk_check_mounts() {
  local project="$1" mode="$2" service="$3" id volume
  id="$(bk_dc "$project" "$mode" ps -q "$service")"
  [ -n "$id" ] || bk_die "$project: no $service container"
  while IFS= read -r volume; do
    [ -n "$volume" ] || continue
    case "$volume" in
      "${project}_"*) ;;
      *) bk_die "$project/$service mounts the volume '$volume', which is not its own: stopping" ;;
    esac
  done < <(docker inspect --format '{{range .Mounts}}{{if eq .Type "volume"}}{{println .Name}}{{end}}{{end}}' "$id")
}

# psql in the project's postgres: bk_psql <project> <mode> <database> [psql args...]
bk_psql() {
  local project="$1" mode="$2" db="$3"
  shift 3
  bk_dc "$project" "$mode" exec -T postgres psql -X -q -v ON_ERROR_STOP=1 -U "$BK_USER" -d "$db" "$@"
}

# The database fingerprint (fingerprint.sql), sorted, on stdout. Read-only.
bk_pg_fingerprint() {
  bk_psql "$1" "$2" "$BK_DB" -f - < "$BK_ROOT/devops/backup/fingerprint.sql" | tr -d '\r' | LC_ALL=C sort
}

# The S3 tools (devops/objectstore/s3tool.py) against the project's objectstore: bk_s3 <project> <mode> <command>
bk_s3() {
  local project="$1" mode="$2"
  shift 2
  bk_dc "$project" "$mode" run --rm -T --no-deps objectstore-init "$@"
}

# The scraping deny-list (OPS-09, compose.scraping.yaml: volume scraping-deny-list): DE-13's sha256 of every removed
# URL and remove-url's audit lines. Not in the database, so backed up and restored on its own. Compose names it
# <project>_scraping-deny-list.
BK_DENY_VOLUME=scraping-deny-list
bk_deny_volume() { printf '%s_%s' "$1" "$BK_DENY_VOLUME"; }

# The project's postgres image (already on this machine): its tar, sort and awk handle the volume, with no network.
bk_tool_image() {
  local id
  id="$(bk_dc "$1" "$2" ps -q postgres)"
  [ -n "$id" ] || bk_die "$1: no postgres container (needed for its image)"
  docker inspect -f '{{.Image}}' "$id"
}

# What a restore of the deny-list must reproduce: the number of keys, the sha256 of the sorted keys, the audit lines.
# Reads the volume (read-only mount): bk_deny_fingerprint <project> <mode>
bk_deny_fingerprint() {
  docker run --rm --network none -v "$(bk_deny_volume "$1"):/deny:ro" --entrypoint sh "$(bk_tool_image "$1" "$2")" -c '
    set -eu
    keys="$(grep -c . /deny/deny-list.txt 2> /dev/null || true)"
    audit="$(grep -c . /deny/remove-url-audit.jsonl 2> /dev/null || true)"
    printf "keys\t%s\n" "${keys:-0}"
    printf "keys_sha256\t%s\n" "$( (sort -u /deny/deny-list.txt 2> /dev/null || true) | grep . | sha256sum | cut -d" " -f1)"
    printf "audit_lines\t%s\n" "${audit:-0}"' | tr -d '\r'
}

# Remove a scratch project: its containers AND its volumes. Never the main one.
bk_remove_project() {
  local project="$1"
  bk_not_main "$project"
  bk_valid_project "$project"
  bk_dc "$project" scratch down --volumes --remove-orphans > /dev/null 2>&1 || bk_say "$project: down failed"
  # Not declared in the compose files above (it is compose.scraping.yaml's), so `down --volumes` leaves it.
  if docker volume inspect "$(bk_deny_volume "$project")" > /dev/null 2>&1; then
    docker volume rm "$(bk_deny_volume "$project")" > /dev/null || bk_say "$project: removing its deny-list volume failed"
  fi
}

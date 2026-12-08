#!/usr/bin/env bash
# The release smoke test (OPS-15, devops/release.md): run against a stack devops/demo/demo.sh started.
# The release workflow's `staging` job runs it; so can you:
#   SKILLFORGE_IMAGE_TAG=local bash devops/release/smoke.sh
#
# Settings (the same names as .env / compose.yaml):
#   SKILLFORGE_IMAGE_TAG   the tag every SkillForge container must run (default: local)
#   COMPOSE_PROJECT_NAME   the compose project (default: skillforge)
#   API_PORT, WEB_PORT     the published ports (default: 8000, 3000)
#
# Every project route needs a login since Backend's BE-16, so it registers a throwaway user (a random
# email and password, role user), and its project round trip runs with that user's token. It changes
# nothing it doesn't undo: the one project it creates, it deletes, then that user (in SQL: Backend has
# no route to delete a user). The token reaches curl from a 0600 file, never a command line.
set -euo pipefail

TAG="${SKILLFORGE_IMAGE_TAG:-local}"
PROJECT="${COMPOSE_PROJECT_NAME:-skillforge}"
API="http://127.0.0.1:${API_PORT:-8000}"
WEB="http://127.0.0.1:${WEB_PORT:-3000}"
# The services built from this repository, and must all run the tag. migrate and model-init have exited
# by now; they count too.
EXPECTED=(api compile-worker migrate model-init web worker)

step() { printf '\n== %s\n' "$*"; }
fail() { printf 'smoke: FAIL: %s\n' "$*" >&2; exit 1; }

# The throwaway user's token, as a curl header file only this user can read.
AUTH="$(mktemp)"
chmod 600 "${AUTH}"
email=""
created=""
# sql 'SQL': runs SQL in the project's postgres container.
sql() {
  local container
  container="$(docker ps -q --filter "label=com.docker.compose.project=${PROJECT}" \
    --filter "label=com.docker.compose.service=postgres" | head -n 1)"
  [ -n "${container}" ] || return 1
  MSYS_NO_PATHCONV=1 docker exec "${container}" psql -U skillforge -d skillforge -v ON_ERROR_STOP=1 -Atc "$1"
}
delete_user() {
  # Only when it owns nothing (the foreign key would refuse anyway): never someone else's data.
  sql "DELETE FROM users WHERE email = '${email}' AND NOT EXISTS (SELECT 1 FROM projects p WHERE p.owner_id = users.id)"
}
cleanup() {
  if [ -n "${created}" ]; then
    curl -sS -o /dev/null --max-time 10 -H "@${AUTH}" -X DELETE "${API}/api/v1/projects/${created}" || true
  fi
  if [ -n "${email}" ]; then
    delete_user > /dev/null 2>&1 || true
  fi
  rm -f "${AUTH}"
}
trap cleanup EXIT

step "every SkillForge container runs the ${TAG} images (project ${PROJECT})"
containers="$(docker ps --all --filter "label=com.docker.compose.project=${PROJECT}" \
  --format '{{.Label "com.docker.compose.service"}} {{.Image}}' | sort)"
printf '%s\n' "${containers}"
for service in "${EXPECTED[@]}"; do
  image="$(printf '%s\n' "${containers}" | awk -v s="${service}" '$1 == s { print $2; exit }')"
  [ -n "${image}" ] || fail "no ${service} container in project ${PROJECT}"
  case "${image}" in
    skillforge-*:"${TAG}") ;;
    *) fail "${service} runs ${image}, not a skillforge-*:${TAG} image" ;;
  esac
done

step "the API answers /health"
health="$(curl -fsS --max-time 10 "${API}/health")" || fail "${API}/health did not answer"
printf '%s\n' "${health}"
printf '%s' "${health}" | grep -q healthy || fail "/health does not say healthy"

step "without a login the API refuses project routes; a new user gets a token"
code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "${API}/api/v1/projects")"
[ "${code}" = 401 ] || fail "GET /api/v1/projects without a login answered HTTP ${code}, not 401"
echo "no login: 401"
email="release-smoke-$(date +%s)-$$-${RANDOM}@example.com"
password="smoke-$(date +%s)-$$-${RANDOM}${RANDOM}${RANDOM}"
registered="$(curl -fsS --max-time 10 -X POST -H 'Content-Type: application/json' \
  --data "{\"email\": \"${email}\", \"password\": \"${password}\", \"full_name\": \"Release smoke\"}" \
  "${API}/api/v1/auth/register")" || fail "POST /api/v1/auth/register failed"
unset password
token="$(printf '%s' "${registered}" | grep -oE '"access_token": ?"[^"]+"' | sed -E 's/.*"([^"]+)"$/\1/' || true)"
unset registered
[ -n "${token}" ] || fail "the register response has no access token"
printf 'Authorization: Bearer %s\n' "${token}" > "${AUTH}"
unset token
echo "registered ${email}"

step "a project goes through the API and the database: create, read, delete, then 404"
name="release smoke ${TAG} $(date +%s)-$$"
response="$(curl -fsS --max-time 10 -X POST -H "@${AUTH}" -H 'Content-Type: application/json' \
  --data "{\"name\": \"${name}\", \"description\": \"devops/release/smoke.sh; deleted by the same run\"}" \
  "${API}/api/v1/projects")" || fail "POST /api/v1/projects failed"
created="$(printf '%s' "${response}" | grep -oE '"id": ?"[0-9a-f-]{36}"' | grep -oE '[0-9a-f-]{36}' || true)"
[ -n "${created}" ] || fail "the create response has no id: ${response}"
echo "created ${created}"
curl -fsS --max-time 10 -H "@${AUTH}" "${API}/api/v1/projects/${created}" | grep -qF "\"${name}\"" \
  || fail "GET /api/v1/projects/${created} does not return the project"
echo "read it back"
code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 -H "@${AUTH}" -X DELETE "${API}/api/v1/projects/${created}")"
[ "${code}" = 204 ] || fail "DELETE answered HTTP ${code}, not 204"
id="${created}"
created=""
code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 -H "@${AUTH}" "${API}/api/v1/projects/${id}")"
[ "${code}" = 404 ] || fail "the deleted project answered HTTP ${code}, not 404"
echo "deleted; it now answers 404"
delete_user > /dev/null || fail "could not delete the smoke user ${email}"
[ "$(sql "SELECT count(*) FROM users WHERE email = '${email}'")" = 0 ] || fail "the smoke user ${email} is still there"
email=""
echo "deleted the smoke user"

step "the web app serves its page and its static assets"
page="$(curl -fsS --max-time 20 "${WEB}/")" || fail "${WEB}/ did not answer"
printf '%s' "${page}" | grep -qi '<html' || fail "${WEB}/ is not an HTML page"
asset="$(printf '%s' "${page}" | grep -oE '/_next/static/[^"]+\.(js|css)' | head -n 1 || true)"
[ -n "${asset}" ] || fail "the page references no /_next/static asset"
curl -fsS -o /dev/null --max-time 20 -w "HTTP %{http_code} ${asset}\n" "${WEB}${asset}" \
  || fail "${asset} did not load"

printf '\nsmoke: passed (%s)\n' "${TAG}"

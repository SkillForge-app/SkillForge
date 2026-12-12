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
# It changes nothing it doesn't undo: the one project it creates, it deletes.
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

created=""
cleanup() {
  if [ -n "${created}" ]; then
    curl -sS -o /dev/null --max-time 10 -X DELETE "${API}/api/v1/projects/${created}" || true
  fi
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

step "a project goes through the API and the database: create, read, delete, then 404"
name="release smoke ${TAG} $(date +%s)-$$"
response="$(curl -fsS --max-time 10 -X POST -H 'Content-Type: application/json' \
  --data "{\"name\": \"${name}\", \"description\": \"devops/release/smoke.sh; deleted by the same run\"}" \
  "${API}/api/v1/projects")" || fail "POST /api/v1/projects failed"
created="$(printf '%s' "${response}" | grep -oE '"id": ?"[0-9a-f-]{36}"' | grep -oE '[0-9a-f-]{36}' || true)"
[ -n "${created}" ] || fail "the create response has no id: ${response}"
echo "created ${created}"
curl -fsS --max-time 10 "${API}/api/v1/projects/${created}" | grep -qF "\"${name}\"" \
  || fail "GET /api/v1/projects/${created} does not return the project"
echo "read it back"
code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 -X DELETE "${API}/api/v1/projects/${created}")"
[ "${code}" = 204 ] || fail "DELETE answered HTTP ${code}, not 204"
id="${created}"
created=""
code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "${API}/api/v1/projects/${id}")"
[ "${code}" = 404 ] || fail "the deleted project answered HTTP ${code}, not 404"
echo "deleted; it now answers 404"

step "the web app serves its page and its static assets"
page="$(curl -fsS --max-time 20 "${WEB}/")" || fail "${WEB}/ did not answer"
printf '%s' "${page}" | grep -qi '<html' || fail "${WEB}/ is not an HTML page"
asset="$(printf '%s' "${page}" | grep -oE '/_next/static/[^"]+\.(js|css)' | head -n 1 || true)"
[ -n "${asset}" ] || fail "the page references no /_next/static asset"
curl -fsS -o /dev/null --max-time 20 -w "HTTP %{http_code} ${asset}\n" "${WEB}${asset}" \
  || fail "${asset} did not load"

printf '\nsmoke: passed (%s)\n' "${TAG}"

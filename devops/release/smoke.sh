#!/usr/bin/env bash
# The release smoke test (OPS-15, devops/release.md): run against a stack devops/demo/demo.sh started, or one
# devops/deploy/deploy.sh deployed. The release workflow's `staging` job runs it; so can you:
#   SKILLFORGE_IMAGE_TAG=local bash devops/release/smoke.sh
#
# Settings (the same names as .env / compose.yaml):
#   SKILLFORGE_IMAGE_TAG   the tag every SkillForge container must run (default: local)
#   COMPOSE_PROJECT_NAME   the compose project (default: skillforge)
#   API_PORT, WEB_PORT     the published ports (default: 8000, 3000)
#
# Login: Backend keeps projects to their owner (BE-04), so every API call carries a token. The test signs in
# through devops/demo/seed.py's demo-account flow (mode token: login, or register the first time), run in the api
# container like devops/compose/integration-check.sh does, as its own account, smoke-...@example.com, with a random
# password that is never stored or printed. The token travels in a header file (mode 600), never on a command line.
#
# It changes nothing it doesn't undo: the one project it creates, it deletes, and at exit (an EXIT trap, so also
# after a failure) it deletes its account through DELETE /auth/me (Backend #223), with the password from a mode-600
# body file. A Backend from before #223 (the release pin ff14b2e) answers 405: the account then stays, owning
# nothing, with no privileges (devops/aws/cleanup-test-accounts.sql removes such leftovers on staging). Any other
# answer fails a smoke test that had passed.
set -euo pipefail

TAG="${SKILLFORGE_IMAGE_TAG:-local}"
PROJECT="${COMPOSE_PROJECT_NAME:-skillforge}"
API="http://127.0.0.1:${API_PORT:-8000}"
WEB="http://127.0.0.1:${WEB_PORT:-3000}"
# The services built from this repository, and must all run the tag. model-init has exited by now; it counts too.
EXPECTED=(api compile-worker model-init web worker)
# One-shots that may be gone: demo.sh leaves migrate's exited container, deploy.sh runs it with `run --rm` and
# `--scale migrate=0`, so it leaves none. When the container is there, it must run the tag too.
OPTIONAL=(migrate)
SEED="$(cd "$(dirname "${BASH_SOURCE[0]}")/../demo" && pwd)/seed.py"

step() { printf '\n== %s\n' "$*"; }
fail() { printf 'smoke: FAIL: %s\n' "$*" >&2; exit 1; }

# The smoke account's "Authorization: Bearer ..." header (empty until it signs in), and the account delete's body.
AUTH_HEADERS="$(mktemp)"
DELETE_BODY="$(mktemp)"
chmod 600 "${AUTH_HEADERS}" "${DELETE_BODY}"
created=""
email=""
password=""
# delete_account: DELETE /auth/me for the smoke account. Prints the HTTP code ("" when it never signed in).
delete_account() {
  [ -n "${email}" ] && [ -s "${AUTH_HEADERS}" ] || return 0
  printf '{"password": "%s"}' "${password}" > "${DELETE_BODY}"
  curl -sS -o /dev/null -w '%{http_code}' --max-time 20 -X DELETE -H "@${AUTH_HEADERS}" \
    -H 'Content-Type: application/json' --data "@${DELETE_BODY}" "${API}/api/v1/auth/me" 2> /dev/null || true
}
cleanup() {
  local status=$? code
  if [ -n "${created}" ]; then
    curl -sS -o /dev/null --max-time 10 -H "@${AUTH_HEADERS}" -X DELETE "${API}/api/v1/projects/${created}" || true
  fi
  code="$(delete_account)"
  rm -f "${AUTH_HEADERS}" "${DELETE_BODY}"
  case "${code}" in
    "") ;;
    204) echo "smoke: deleted the account ${email} (DELETE /auth/me)" ;;
    405) echo "smoke: left ${email}: this Backend has no DELETE /auth/me (before Backend #223)" ;;
    *)
      printf 'smoke: FAIL: DELETE /auth/me answered %s, not 204: %s is left\n' "${code}" "${email}" >&2
      [ "${status}" != 0 ] || exit 1
      ;;
  esac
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
for service in "${OPTIONAL[@]}"; do
  image="$(printf '%s\n' "${containers}" | awk -v s="${service}" '$1 == s { print $2; exit }')"
  case "${image}" in
    "") echo "${service}: no container (deploy.sh removes it after the migrations): not checked" ;;
    skillforge-*:"${TAG}") ;;
    *) fail "${service} runs ${image}, not a skillforge-*:${TAG} image" ;;
  esac
done

step "the API answers /health"
health="$(curl -fsS --max-time 10 "${API}/health")" || fail "${API}/health did not answer"
printf '%s\n' "${health}"
printf '%s' "${health}" | grep -q healthy || fail "/health does not say healthy"

step "sign in: the smoke account's token, from devops/demo/seed.py token in the api container"
api_container="$(docker ps --filter "label=com.docker.compose.project=${PROJECT}" \
  --filter label=com.docker.compose.service=api --format '{{.ID}}' | head -n 1 | tr -d '\r')"
[ -n "${api_container}" ] || fail "no running api container in project ${PROJECT}"
[ -f "${SEED}" ] || fail "no ${SEED}"
email="smoke-$(date +%s)-$$@example.com"
# The password reaches seed.py through the environment (-e NAME, no value on the command line). It stays in this
# shell for the account delete at exit, and is never printed.
password="smoke-$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
token="$(SEED_DEMO_EMAIL="${email}" SEED_DEMO_PASSWORD="${password}" \
  docker exec -i -e SEED_DEMO_EMAIL -e SEED_DEMO_PASSWORD "${api_container}" python - token < "${SEED}" | tr -d '\r')" \
  || fail "devops/demo/seed.py token failed in the api container (is register/login answering?)"
[ -n "${token}" ] || fail "devops/demo/seed.py token printed no token"
printf 'Authorization: Bearer %s\n' "${token}" > "${AUTH_HEADERS}"
unset token
echo "signed in as ${email}"

step "a project goes through the API and the database: create, read, delete, then 404"
name="release smoke ${TAG} $(date +%s)-$$"
response="$(curl -fsS --max-time 10 -X POST -H "@${AUTH_HEADERS}" -H 'Content-Type: application/json' \
  --data "{\"name\": \"${name}\", \"description\": \"devops/release/smoke.sh; deleted by the same run\"}" \
  "${API}/api/v1/projects")" || fail "POST /api/v1/projects failed"
created="$(printf '%s' "${response}" | grep -oE '"id": ?"[0-9a-f-]{36}"' | grep -oE '[0-9a-f-]{36}' || true)"
[ -n "${created}" ] || fail "the create response has no id: ${response}"
echo "created ${created}"
curl -fsS --max-time 10 -H "@${AUTH_HEADERS}" "${API}/api/v1/projects/${created}" | grep -qF "\"${name}\"" \
  || fail "GET /api/v1/projects/${created} does not return the project"
echo "read it back"
code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 -H "@${AUTH_HEADERS}" -X DELETE "${API}/api/v1/projects/${created}")"
[ "${code}" = 204 ] || fail "DELETE answered HTTP ${code}, not 204"
id="${created}"
created=""
code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 -H "@${AUTH_HEADERS}" "${API}/api/v1/projects/${id}")"
[ "${code}" = 404 ] || fail "the deleted project answered HTTP ${code}, not 404"
echo "deleted; it now answers 404"

step "the web app serves its page and its static assets"
page="$(curl -fsS --max-time 20 "${WEB}/")" || fail "${WEB}/ did not answer"
printf '%s' "${page}" | grep -qi '<html' || fail "${WEB}/ is not an HTML page"
asset="$(printf '%s' "${page}" | grep -oE '/_next/static/[^"]+\.(js|css)' | head -n 1 || true)"
[ -n "${asset}" ] || fail "the page references no /_next/static asset"
curl -fsS -o /dev/null --max-time 20 -w "HTTP %{http_code} ${asset}\n" "${WEB}${asset}" \
  || fail "${asset} did not load"

# P0-8 (F-11): the release stack and staging must never be indexed. Frontend makes a build noindex unless it is
# built with NEXT_PUBLIC_INDEXABLE=true, which nothing in devops/ sets. Here-strings, not `printf | grep -q`: under
# pipefail an early grep exit can fail the printf (SIGPIPE).
step "the web app asks not to be indexed: a noindex robots meta tag, and robots.txt disallows /"
meta="$(grep -oiE '<meta name="robots" content="[^"]*"' <<< "${page}" | head -n 1 || true)"
[ -n "${meta}" ] || fail "${WEB}/ has no robots meta tag (a Frontend from before P0-8?)"
echo "${meta}"
grep -qi 'noindex' <<< "${meta}" || fail "${WEB}/ is indexable: ${meta}"
robots="$(curl -fsS --max-time 10 "${WEB}/robots.txt" | tr -d '\r')" || fail "${WEB}/robots.txt did not answer"
grep -qxE 'Disallow: /' <<< "${robots}" || fail "${WEB}/robots.txt does not disallow /: $(tr '\n' ' ' <<< "${robots}")"
echo "robots.txt: Disallow: /"

printf '\nsmoke: passed (%s)\n' "${TAG}"

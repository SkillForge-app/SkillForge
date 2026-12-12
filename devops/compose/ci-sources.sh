#!/usr/bin/env bash
# backend/, frontend/ and ai/ for the compose workflow's web, api and worker jobs (OPS-03), chosen
# the way releases choose them (devops/release.md):
#   1. a workflow_dispatch input (BACKEND_REF, FRONTEND_REF, AI_REF: a branch) replaces the folder in
#      the checkout with that branch's;
#   2. a folder in the checkout is used as it is (a PR into Backend or Frontend tests its own code);
#   3. a folder the checkout lacks (DevOps, main today) comes from the commit devops/release/sources.env
#      pins, exported by devops/demo/fetch-sources.sh into .demo/src/.
# Writes to $GITHUB_ENV what compose and demo.sh read: SKILLFORGE_BACKEND_SRC, DEMO_FRONTEND_CONTEXT,
# DEMO_ROOT, DEMO_BACKEND_REF, DEMO_FRONTEND_REF. Never touches the index beyond the input folders.
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
cd "${ROOT}"
OUT="${GITHUB_ENV:-/dev/stdout}"

say() { printf 'ci-sources: %s\n' "$*"; }

take() {
  local dir="$1" ref="$2"
  git check-ref-format --branch "${ref}" > /dev/null || { say "ERROR: '${ref}' is not a branch name" >&2; exit 1; }
  git fetch --quiet --no-tags --depth=1 origin "refs/heads/${ref}"
  rm -rf "${dir:?}"
  git checkout FETCH_HEAD -- "${dir}"
  say "${dir}/: branch ${ref} at $(git rev-parse --short=12 FETCH_HEAD) (input)"
}

[ -z "${AI_REF:-}" ] || take ai "${AI_REF}"
[ -z "${BACKEND_REF:-}" ] || take backend "${BACKEND_REF}"
[ -z "${FRONTEND_REF:-}" ] || take frontend "${FRONTEND_REF}"

# DEMO_BACKEND_REF / DEMO_FRONTEND_REF: the pinned commits (checked: full SHAs).
pins="$(bash devops/release/sources.sh)"
while IFS= read -r line; do
  export "${line?}"
done <<< "${pins}"
bash devops/demo/fetch-sources.sh

backend=./backend
[ -f backend/app/main.py ] || backend=./.demo/src/backend
frontend=./frontend
[ -f frontend/package.json ] || frontend=./.demo/src/frontend
{
  printf '%s\n' "${pins}"
  echo "SKILLFORGE_BACKEND_SRC=${backend}"
  echo "DEMO_FRONTEND_CONTEXT=${frontend}"
  echo "DEMO_ROOT=${ROOT}"
} >> "${OUT}"
say "backend/ from ${backend}, frontend/ from ${frontend}, ai/ from $( [ -n "${AI_REF:-}" ] && echo "branch ${AI_REF}" || echo "this checkout")"

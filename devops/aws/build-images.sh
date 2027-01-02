#!/usr/bin/env bash
# Builds a release tag's skillforge-* images the way devops/deploy/deploy.sh builds them on a host, and pushes them
# to a registry, so the 2 GiB staging host only pulls them (OPS-04, devops/aws/README.md). The deploy-staging
# workflow runs it on a GitHub runner; it also runs locally with --no-push.
#
#   bash devops/aws/build-images.sh <tag> <registry> <release checkout> [--no-push]
#
# <release checkout> is a checkout of <tag> (its HEAD must be the tag's commit). The images are tagged
# <registry>/skillforge-<name>:<version>, the names deploy.sh pulls with SKILLFORGE_DEPLOY_REGISTRY=<registry>.
# What is already in the registry is left alone (ECR's tags are immutable); when every image is there, nothing is
# built.
#
# Same build as on a host: the release's compose.yaml + devops/deploy/compose.production.yaml with the production
# profile, backend/ and frontend/ from the release itself or from the commits it pins (devops/release/sources.env,
# fetched by devops/demo/fetch-sources.sh), and SKILLFORGE_IMAGE_TAG = the version. Build arguments come from the
# compose files' defaults and this script's environment (production.env.example sets none), so a build-time setting
# in Parameter Store would NOT reach these images. Today: web's API_INTERNAL_URL keeps its default, http://api:8000,
# and web's NEXT_PUBLIC_SITE_URL comes from the environment (deploy-staging.yml sets it) or compose.production.yaml's
# default, the staging origin.
set -euo pipefail

TAG_RE='^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-rc\.[1-9][0-9]*)?$'

say() { printf 'build-images: %s\n' "$*"; }
die() { printf 'build-images: ERROR: %s\n' "$*" >&2; exit 1; }

if [ "$#" -lt 3 ] || [ "$#" -gt 4 ]; then
  die "usage: build-images.sh <tag> <registry> <release checkout> [--no-push]"
fi
TAG="$1"
REGISTRY="${2%/}"
PUSH=1
if [ "${4:-}" = --no-push ]; then PUSH=0; elif [ -n "${4:-}" ]; then die "unknown option '$4'"; fi
[[ "${TAG}" =~ ${TAG_RE} ]] || die "'${TAG}' is not vX.Y.Z or vX.Y.Z-rc.N"
[[ "${REGISTRY}" =~ ^[a-z0-9.-]+(:[0-9]+)?(/[a-z0-9._/-]+)?$ ]] || die "'${REGISTRY}' is not a registry host"

REL="$(cd "$3" && pwd)" || die "no directory $3"
commit="$(git -C "${REL}" rev-parse --verify --quiet "refs/tags/${TAG}^{commit}")" || die "no tag ${TAG} in ${REL}"
[ "$(git -C "${REL}" cat-file -t "refs/tags/${TAG}")" = tag ] || die "${TAG} is a lightweight tag; releases are annotated"
[ "$(git -C "${REL}" rev-parse HEAD)" = "${commit}" ] || die "${REL} is not at ${TAG}'s commit ${commit:0:12}"
for file in compose.yaml devops/deploy/compose.production.yaml devops/deploy/production.env.example; do
  [ -f "${REL}/${file}" ] || die "${TAG} has no ${file}: it predates OPS-07, so deploy.sh can't deploy it"
done

native() { if command -v cygpath > /dev/null 2>&1; then cygpath -m "$1"; else printf '%s\n' "$1"; fi; }

# deploy.sh's use_release and fetch_sources, unchanged.
export SKILLFORGE_IMAGE_TAG="${TAG#v}"
DEPLOY_ROOT="$(native "${REL}")"
if [ -f "${REL}/devops/release/sources.env" ]; then
  out="$(cd "${REL}" && bash devops/release/sources.sh)" || die "devops/release/sources.sh refused ${TAG}'s sources.env"
  mapfile -t refs <<< "${out}"
  (cd "${REL}" && env "${refs[@]}" bash devops/demo/fetch-sources.sh) || die "could not fetch backend/ and frontend/"
fi
if [ -f "${REL}/backend/app/main.py" ]; then SKILLFORGE_BACKEND_SRC=./backend; else SKILLFORGE_BACKEND_SRC=./.demo/src/backend; fi
if [ -f "${REL}/frontend/package.json" ]; then DEPLOY_FRONTEND_CONTEXT=./frontend; else DEPLOY_FRONTEND_CONTEXT=./.demo/src/frontend; fi
export DEPLOY_ROOT SKILLFORGE_BACKEND_SRC DEPLOY_FRONTEND_CONTEXT

# Compose needs a value for these to read its files at all. None of them is a build argument, so none reaches an
# image; the host has the real ones.
export POSTGRES_PASSWORD=build-only-not-used OPENROUTER_API_KEY="" ONCALL_TELEGRAM_BOT_TOKEN="" ONCALL_TELEGRAM_CHAT_ID=""

dc() {
  docker compose --project-name skillforge-build --project-directory "${DEPLOY_ROOT}" \
    --env-file "${DEPLOY_ROOT}/devops/deploy/production.env.example" \
    -f "${DEPLOY_ROOT}/compose.yaml" -f "${DEPLOY_ROOT}/devops/deploy/compose.production.yaml" \
    --profile production "$@"
}

mapfile -t images < <(dc config --images | tr -d '\r' | grep '^skillforge-' | sort -u)
[ "${#images[@]}" -gt 0 ] || die "the production profile has no skillforge-* image"
say "${TAG}: ${images[*]}"

missing=()
for img in "${images[@]}"; do
  if [ "${PUSH}" = 1 ] && docker buildx imagetools inspect "${REGISTRY}/${img}" > /dev/null 2>&1; then
    say "${REGISTRY}/${img}: in the registry already"
  else
    missing+=("${img}")
  fi
done
if [ "${#missing[@]}" = 0 ]; then
  say "every image is in the registry: nothing to build"
  exit 0
fi

say "building (backend/ from ${SKILLFORGE_BACKEND_SRC}, frontend/ from ${DEPLOY_FRONTEND_CONTEXT})"
dc build || die "the build failed"

for img in "${missing[@]}"; do
  docker image inspect "${img}" > /dev/null 2>&1 || die "the build made no ${img}"
  if [ "${PUSH}" = 1 ]; then
    docker tag "${img}" "${REGISTRY}/${img}"
    say "push ${REGISTRY}/${img}"
    docker push --quiet "${REGISTRY}/${img}" > /dev/null \
      || die "docker push ${REGISTRY}/${img} failed (is there an ECR repository ${img%%:*}? terraform/locals.tf, images)"
  else
    say "built ${img} (not pushed: --no-push)"
  fi
done
say "done"

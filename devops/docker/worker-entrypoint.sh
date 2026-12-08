#!/bin/sh
# The Python images' entrypoint (DevOps): reads the compose secrets a service was given, then runs the
# command. The ENTRYPOINT of python.Dockerfile's `worker`, `ai` and `api` targets, so every command in
# those images (the API, migrate, the RQ worker, the compile worker, model-init, CI's checks) goes
# through it. Each service is given only its own secrets; one it wasn't given has no file and
# exports nothing:
#
#   /run/secrets/openrouter_api_key   -> OPENROUTER_API_KEY   (worker)
#   /run/secrets/jwt_secret_key       -> JWT_SECRET_KEY       (api)
#   /run/secrets/session_secret_key   -> SESSION_SECRET_KEY   (api)
#
# Why a secret file and not `environment:`: an environment variable is part of the container's
# configuration, which `docker inspect` (and anything allowed GET /containers/{id}/json, like the
# monitoring stack's socket proxy) shows in plain text. A compose secret sourced from an
# environment variable is copied into /run/secrets inside the container only: no host file, no
# mount, nothing in `docker inspect`. This script exports it to the service's process alone.
#
# No file, or an empty one: nothing is exported (fake mode has no OpenRouter key; compose creates no
# file for an empty value). A value is never printed: no `set -x`, no echo.
set -eu

# from_secret NAME VARIABLE: exports VARIABLE from /run/secrets/NAME when that file is not empty.
from_secret() {
  if [ -s "/run/secrets/$1" ]; then
    export "$2=$(cat "/run/secrets/$1")"
  fi
}
from_secret openrouter_api_key OPENROUTER_API_KEY
from_secret jwt_secret_key JWT_SECRET_KEY
from_secret session_secret_key SESSION_SECRET_KEY

exec "$@"

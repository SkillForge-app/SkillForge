#!/usr/bin/env bash
# The autoscaler's checks that need no running stack (OPS-20). .github/workflows/autoscale.yml runs this, and so
# can you:
#   bash devops/autoscale/checks.sh
# Needs Docker (promtool from the pinned Prometheus image; the autoscaler image) and Bash.
set -euo pipefail
export MSYS_NO_PATHCONV=1 # Git Bash on Windows: keep /paths as they are for docker

ROOT="$(git rev-parse --show-toplevel)"
cd "${ROOT}"
MOUNT="$(pwd -W 2> /dev/null || pwd)"

step() { printf '\n== %s\n' "$*"; }
fail() { printf 'autoscale-checks: ERROR: %s\n' "$*" >&2; exit 1; }

export ONCALL_TELEGRAM_BOT_TOKEN="${ONCALL_TELEGRAM_BOT_TOKEN-}" ONCALL_TELEGRAM_CHAT_ID="${ONCALL_TELEGRAM_CHAT_ID-}"
export OPENROUTER_API_KEY="${OPENROUTER_API_KEY-}"
ENV_FILE=.env
[ -f "${ENV_FILE}" ] || ENV_FILE=.env.example
FILES=(-f compose.yaml -f devops/autoscale/compose.autoscale.yaml -f devops/monitoring/compose.monitoring.yaml)
dc() { docker compose --env-file "${ENV_FILE}" "${FILES[@]}" --profile api --profile worker --profile autoscale "$@"; }

step "the overlay is valid with compose.yaml and the monitoring overlay"
dc config --quiet

step "only the autoscaler mounts the Docker socket, and no service of the overlay publishes a port"
config="$(dc --profile autoscale-load --profile monitoring config --format json)"
printf '%s' "${config}" | docker run --rm -i --network none --entrypoint python \
  "$(dc config --images | grep -m1 '^skillforge-autoscaler:' || echo skillforge-autoscaler:local)" -c '
import json, sys
services = json.load(sys.stdin)["services"]
sock = sorted(n for n, s in services.items()
              for v in s.get("volumes", []) if v.get("source") == "/var/run/docker.sock")
print("services with the Docker socket:", sock)
assert set(sock) <= {"autoscaler", "docker-socket-proxy"}, sock   # the proxy is monitoring'"'"'s (OPS-10)
for name in ("autoscaler", "autoscale-load"):
    assert not services[name].get("ports"), f"{name} publishes a port"
    assert services[name].get("cap_drop") == ["ALL"], f"{name} keeps capabilities"
assert not any(v.get("source") == "/var/run/docker.sock" for v in services["autoscale-load"].get("volumes", []))
assert "OPENROUTER_API_KEY" not in services["autoscaler"].get("environment", {}), "the key is in the environment"
print("ok")
'

step "every image is pinned by digest (the autoscaler's base images included)"
grep -E '^ARG (DOCKER_CLI|PYTHON)_IMAGE=' devops/docker/autoscale.Dockerfile | tee /dev/stderr | grep -vq '@sha256:' \
  && fail "an autoscale.Dockerfile base image is not pinned by digest"
echo "ok"

step "policy unit tests (in the autoscaler image: its Python and dependencies)"
docker run --rm --network none --entrypoint python -v "${MOUNT}/devops/autoscale:/src:ro" -w /src \
  -e PYTHONDONTWRITEBYTECODE=1 "$(dc config --images | grep -m1 '^skillforge-autoscaler:')" \
  -m unittest discover -s tests -v

PROMETHEUS="$(dc --profile monitoring config --images | grep -m1 '^prom/prometheus:')"
promtool() { docker run --rm --network none --entrypoint promtool -v "${MOUNT}:/w:ro" -w /w "${PROMETHEUS}" "$@"; }

step "the alert rules are valid, and their tests pass"
promtool check rules devops/monitoring/rules/autoscale.yaml
promtool test rules devops/autoscale/tests/alerts_test.yaml

step "Prometheus config is valid (rule paths as mounted in the container)"
docker run --rm --network none --entrypoint promtool \
  -v "${MOUNT}/devops/monitoring/prometheus.yml:/etc/prometheus/prometheus.yml:ro" \
  -v "${MOUNT}/devops/monitoring/rules:/etc/prometheus/rules/ops:ro" \
  -v "${MOUNT}/ai/ops:/etc/prometheus/rules/ai:ro" \
  "${PROMETHEUS}" check config /etc/prometheus/prometheus.yml

printf '\nautoscale-checks: all checks passed\n'

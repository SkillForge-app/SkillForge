# The Python images (OPS-03): Backend's code (backend/) and AI's code (ai/) in one environment, because
# both the API and the workers import both. This file is DevOps-owned. Three targets:
#
#   api     uvicorn backend.app.main:app        (compose `migrate`, `api`)
#   worker  the RQ worker and the compile worker (compose `model-init`, `worker`, `compile-worker`)
#   ai      AI's code alone, no backend/        (monitoring's `ai-metrics`)
#
# Build context: the repo root, filtered by python.Dockerfile.dockerignore (an allow-list next to this
# file): ai/ and DevOps's own files. backend/ comes in as the named context `backend`, because on
# department branches it is not in the checkout (compose.yaml: additional_contexts, from ./backend
# or the export devops/demo/fetch-sources.sh makes). Only app/, migrations/, alembic.ini and the lock
# are taken from it; never tests/, .env or a venv.
#
# Dependencies: AI's lock and Backend's lock, both installed hash-checked with --no-deps. The two
# locks pin some of the same packages at different versions (pydantic, psycopg, boto3, ...), and one
# environment can hold only one of each. Backend's pins win: they are the versions the API was tested
# with, and the API and the workers must agree on what they share (SQLAlchemy models, RQ, Redis).
# The install log lists each package that changed ("- old / + new"), and `pip check` then fails the
# build if any package's declared requirements are not met, AI's own included.
#
# ai/ is installed as a package (`skillforge`, editable, built by its own build backend, hatchling,
# hash-pinned in ai-build-requirements.txt). Editable, not a wheel: AI's code finds prompts/,
# examples/, ops/ and evaluation/'s data through its folder (Path(__file__).parents[2]), which a
# wheel would not keep. So /app/ai stays a real folder, and Python finds `core` and `evaluation`
# through the installed package's .pth file, with no PYTHONPATH and no sys.path changes in code.
# Backend's code is not a package: /app is on PYTHONPATH for `backend.app...`, as before.

# The same Python as before (3.11, >= 3.11.5 for ai/), Debian slim, pinned by digest (multi-arch
# index) to an image at least two weeks old.
ARG PYTHON_IMAGE=python:3.11.17-slim-bookworm@sha256:f06d01d4ba3f8ad5af45a3ec87df19c1d317d8e8961edc0fabda61811af6f7cf

# ---------------------------------------------------------------- uv
FROM ${PYTHON_IMAGE} AS uv
# uv from its release tarball, checked by sha256 (slim has no curl). The same version as CI.
ARG UV_VERSION=0.13.0
ARG UV_SHA256_X86_64=1468ebd5a5541121837c5a2817b9972ba6090fa6caa3d142620850a47fb75154
ARG UV_SHA256_AARCH64=3ccfb6af6e242433eb552f7d9676abd5412c6595c497e990d9c8cb7b5bd4d2c3
RUN set -eu; \
    arch="$(uname -m)"; \
    case "${arch}" in \
      x86_64) sha="${UV_SHA256_X86_64}" ;; \
      aarch64) sha="${UV_SHA256_AARCH64}" ;; \
      *) echo "unsupported architecture ${arch}" >&2; exit 1 ;; \
    esac; \
    name="uv-${arch}-unknown-linux-gnu"; \
    python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], '/tmp/uv.tar.gz')" \
      "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/${name}.tar.gz"; \
    echo "${sha}  /tmp/uv.tar.gz" | sha256sum -c -; \
    tar -xzf /tmp/uv.tar.gz -C /usr/local/bin --strip-components=1 "${name}/uv"; \
    rm /tmp/uv.tar.gz; \
    uv --version
# The image's own Python, never a downloaded one.
ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

# ---------------------------------------------------------------- AI's dependencies, and ai/ itself
FROM uv AS deps-ai
WORKDIR /app/ai
COPY ai/pyproject.toml ai/uv.lock ./
# The same set as `uv sync --locked --extra pgvector` (pgvector: the worker reads DE's knowledge view).
RUN --mount=type=cache,target=/root/.cache/uv set -eu; \
    uv export --locked --no-dev --no-emit-project --extra pgvector \
      --format requirements-txt --output-file /tmp/ai-requirements.txt > /dev/null; \
    uv venv /app/.venv --python /usr/local/bin/python; \
    uv pip install --python /app/.venv/bin/python --require-hashes --no-deps \
      --requirement /tmp/ai-requirements.txt
# ai/ as the `skillforge` package. The editable wheel holds only metadata and a .pth file naming
# /app/ai (printed in the build log), so it is built from pyproject.toml and the two packages'
# __init__.py alone, not their code: a code change does not rebuild this layer. The build backend
# runs in its own venv, which is thrown away; the runtime venv never holds hatchling.
COPY devops/docker/ai-build-requirements.txt /tmp/ai-build-requirements.txt
COPY ai/core/__init__.py core/__init__.py
COPY ai/evaluation/__init__.py evaluation/__init__.py
RUN --mount=type=cache,target=/root/.cache/uv set -eu; \
    uv venv /tmp/build --python /usr/local/bin/python; \
    uv pip install --python /tmp/build/bin/python --require-hashes --no-deps \
      --requirement /tmp/ai-build-requirements.txt; \
    mkdir -p /tmp/wheels; \
    /tmp/build/bin/python -c "import sys, hatchling.build as b; print(b.build_editable(sys.argv[1]))" /tmp/wheels; \
    /tmp/build/bin/python -c "import sys, zipfile; z = zipfile.ZipFile(sys.argv[1]); [print(n, '->', z.read(n).decode().strip()) for n in z.namelist() if n.endswith('.pth')]" /tmp/wheels/*.whl; \
    uv pip install --python /app/.venv/bin/python --no-deps /tmp/wheels/*.whl; \
    rm -rf /tmp/build /tmp/wheels core evaluation; \
    uv pip check --python /app/.venv/bin/python

# ---------------------------------------------------------------- plus Backend's dependencies
FROM deps-ai AS deps
WORKDIR /app/backend
COPY --from=backend pyproject.toml uv.lock ./
# Installed over AI's set: where both locks pin a package, Backend's version replaces AI's (above).
RUN --mount=type=cache,target=/root/.cache/uv set -eu; \
    uv export --locked --no-dev --no-emit-project \
      --format requirements-txt --output-file /tmp/backend-requirements.txt > /dev/null; \
    uv pip install --python /app/.venv/bin/python --require-hashes --no-deps \
      --requirement /tmp/backend-requirements.txt; \
    uv pip check --python /app/.venv/bin/python

# ---------------------------------------------------------------- backend/'s runtime files
FROM ${PYTHON_IMAGE} AS backend-src
COPY --from=backend app /src/backend/app
COPY --from=backend migrations /src/backend/migrations
COPY --from=backend alembic.ini pyproject.toml uv.lock /src/backend/
# A checkout's caches and env files never go further, even if they sit inside app/.
RUN find /src/backend \( -name __pycache__ -o -name '*.py[cod]' -o -name '.env*' \) -prune -exec rm -rf {} +

# ---------------------------------------------------------------- common runtime
FROM ${PYTHON_IMAGE} AS base
ENV PATH=/app/.venv/bin:${PATH} \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    # The pinned embedding model lives in the `models` volume (written only by model-init).
    SKILLFORGE_MODEL_CACHE=/models \
    # LiteLLM must not download its price map at import (AI review F17; ai/core sets it too).
    LITELLM_LOCAL_MODEL_COST_MAP=True \
    # Hugging Face's download cache (xet). The app user has no home folder, so the default
    # (~/.cache/huggingface) is not writable; the model itself goes to /models, not here.
    HF_HOME=/tmp/huggingface
# /models and /artifacts are owned by app, so an empty named volume mounted there takes that owner on
# its first mount and the non-root services can write to it (model-init: /models; the workers:
# /artifacts). Read-only mounts elsewhere.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app \
    && mkdir /models /artifacts \
    && chown app:app /models /artifacts
WORKDIR /app
# Read-only for the app user: no service writes to its own code.
COPY ai /app/ai
COPY devops/docker/worker_check.py devops/docker/worker_health.py /app/devops/
# Exports OPENROUTER_API_KEY from the compose secret /run/secrets/openrouter_api_key, if there is one,
# then runs the command: the key stays out of the container's configuration (docker inspect).
COPY --chmod=0555 devops/docker/worker-entrypoint.sh /app/devops/worker-entrypoint.sh

# ---------------------------------------------------------------- ai (monitoring's ai-metrics)
FROM base AS ai
COPY --from=deps-ai /app/.venv /app/.venv
USER app
ENTRYPOINT ["/app/devops/worker-entrypoint.sh"]
CMD ["python", "/app/devops/worker_check.py", "--once"]

# ---------------------------------------------------------------- backend + ai
FROM base AS app
COPY --from=deps /app/.venv /app/.venv
COPY --from=backend-src /src/backend /app/backend
# Backend's import root only (`backend.app...`). ai/ is NOT on it: `core` and `evaluation` come from
# the installed package.
ENV PYTHONPATH=/app

# ---------------------------------------------------------------- api
FROM app AS api
# OPS-11: who may set X-Forwarded-Proto / X-Forwarded-For. Prints the IPv4 subnets this container
# is directly attached to (its compose network), from the routing table, comma-separated. Those
# are the only peers that can reach it: the web container (the Next.js /api rewrite) and the
# network's gateway, which is where traffic to the 127.0.0.1-published port (and so Codespaces'
# HTTPS forwarding) comes from. Read at start rather than pinned in compose.yaml: a fixed subnet
# would clash when a second project runs from the same file (devops/backup drills, -p <name>).
# Never the default route and never 0.0.0.0/0, so it can't widen to `*`; exits non-zero if it
# finds nothing, and then the API does not start. devops/security.md, "HTTPS".
# Run with `python` (no shebang): a Windows checkout gives this file CRLF line ends, and Python
# reads those; a shebang line would not.
COPY --chmod=0444 <<'EOF' /usr/local/lib/compose_subnets.py
import ipaddress
import socket
import struct
import sys

RTF_GATEWAY = 0x2
nets = []
with open("/proc/net/route") as table:
    next(table)
    for line in table:
        iface, dest, _gateway, flags, _, _, _, mask = line.split()[:8]
        if iface == "lo" or int(flags, 16) & RTF_GATEWAY or int(mask, 16) == 0:
            continue
        addr = socket.inet_ntoa(struct.pack("<I", int(dest, 16)))
        netmask = socket.inet_ntoa(struct.pack("<I", int(mask, 16)))
        nets.append(str(ipaddress.ip_network(f"{addr}/{netmask}")))
if not nets:
    sys.exit("compose_subnets: no directly attached IPv4 network")
print(",".join(sorted(set(nets))))
EOF
USER app
EXPOSE 8000
# The OpenRouter key, as for the worker: the entrypoint exports /run/secrets/openrouter_api_key when compose gives
# the api that secret (real mode). In real mode the api calls models itself, synchronously: the request analysis
# and safety screening on POST /design-runs, the spec screening on POST /runs. Empty in fake mode: no key exported.
ENTRYPOINT ["/app/devops/worker-entrypoint.sh"]
# --proxy-headers: the scheme and client address come from X-Forwarded-* (Codespaces terminates
# TLS), but only from the subnets above, never `*`. --no-server-header: no "server: uvicorn".
# Shell form only to fill in the subnets; `exec` replaces the shell, so uvicorn gets the signals.
CMD ["sh", "-c", "trusted=\"$(python /usr/local/lib/compose_subnets.py)\" && exec uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"$trusted\" --no-server-header"]

# ---------------------------------------------------------------- backend-tests (CI only)
# The worker's environment plus Backend's locked dev group (pytest, ...), to run Backend's tests that
# need ai/ (the compose workflow's `worker` job; the tests are mounted, never copied in). Never
# used by a service.
FROM app AS backend-tests
COPY --from=uv /usr/local/bin/uv /usr/local/bin/uv
COPY --from=backend pyproject.toml uv.lock /tmp/backend/
RUN --mount=type=cache,target=/root/.cache/uv set -eu; \
    cd /tmp/backend; \
    uv export --locked --only-group dev --no-emit-project \
      --format requirements-txt --output-file /tmp/backend-dev.txt > /dev/null; \
    uv pip install --python /app/.venv/bin/python --require-hashes --no-deps \
      --requirement /tmp/backend-dev.txt; \
    uv pip check --python /app/.venv/bin/python; \
    rm -rf /tmp/backend /tmp/backend-dev.txt /usr/local/bin/uv
USER app

# ---------------------------------------------------------------- worker (the default target)
FROM app AS worker
USER app
ENTRYPOINT ["/app/devops/worker-entrypoint.sh"]
# compose.yaml sets each service's command; by itself the image checks the model and exits.
CMD ["python", "/app/devops/worker_check.py", "--once"]

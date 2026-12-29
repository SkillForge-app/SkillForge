# BE-19's load generator (OPS-13): Locust and the locustfile from the pinned backend/ commit
# (devops/perf/sources.env). Dependencies: Backend's lock, its `performance` group only, installed
# hash-checked, the way python.Dockerfile installs Backend's main set. Nothing else of backend/ comes in.
#
# Build context: devops/perf/ (filtered by locust.Dockerfile.dockerignore); backend/ comes in as the named
# context `backend` (compose.perf.yaml: the export run.sh makes).

# The same Python as the API image (python.Dockerfile), pinned by digest.
ARG PYTHON_IMAGE=python:3.11.17-slim-bookworm@sha256:f06d01d4ba3f8ad5af45a3ec87df19c1d317d8e8961edc0fabda61811af6f7cf

FROM ${PYTHON_IMAGE} AS deps
# uv from its release tarball, checked by sha256: the same version and checksums as python.Dockerfile.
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
    rm /tmp/uv.tar.gz
ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1
WORKDIR /src
COPY --from=backend pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv set -eu; \
    uv export --locked --only-group performance --no-emit-project \
      --format requirements-txt --output-file /tmp/performance.txt > /dev/null; \
    uv venv /app/.venv --python /usr/local/bin/python; \
    uv pip install --python /app/.venv/bin/python --require-hashes --no-deps \
      --requirement /tmp/performance.txt; \
    uv pip check --python /app/.venv/bin/python; \
    /app/.venv/bin/locust --version

FROM ${PYTHON_IMAGE}
ENV PATH=/app/.venv/bin:${PATH} \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    HOME=/tmp
COPY --from=deps /app/.venv /app/.venv
# The locustfile imports backend.performance.sse_client: backend/ is a namespace package under /app.
COPY --from=backend performance /app/backend/performance
# DevOps's additions: the HTTP-only summary listener and the post-run summary (devops/perf/locust/).
COPY locust /app/perf
RUN find /app/backend /app/perf \( -name __pycache__ -o -name '*.py[cod]' \) -prune -exec rm -rf {} + \
    && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin locust
USER 10001
WORKDIR /app
ENTRYPOINT ["locust"]

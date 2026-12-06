# The API image (OPS-03): FastAPI from backend/ (Backend's code; this file is DevOps-owned).
# Build context: backend/. Used by the `migrate` and `api` services in compose.yaml:
#   docker compose --profile api up -d --build
# api.Dockerfile.dockerignore (next to this file) decides what of backend/ is sent to the build.
#
# Backend's code imports `backend.app...`, so the image keeps that layout: the code is in
# /app/backend and /app is the import root. Dependencies come from backend/pyproject.toml and
# backend/uv.lock (installed with uv, like ai/).

# Python 3.11 (the same as ai/, because the worker will run both), Debian slim, pinned by digest
# (multi-arch index) to an image at least two weeks old.
ARG PYTHON_IMAGE=python:3.11.17-slim-bookworm@sha256:f06d01d4ba3f8ad5af45a3ec87df19c1d317d8e8961edc0fabda61811af6f7cf

# ---------------------------------------------------------------- dependencies
FROM ${PYTHON_IMAGE} AS deps
# uv, the same version as CI, from its release tarball checked by sha256 (slim has no curl).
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
# The image's own Python, never a downloaded one; the venv lives outside the code folder.
ENV UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1
WORKDIR /app/backend
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project

# ---------------------------------------------------------------- runtime
FROM ${PYTHON_IMAGE} AS runtime
ENV PATH=/app/.venv/bin:${PATH} \
    PYTHONPATH=/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=deps /app/.venv /app/.venv
# Read-only for the app user: the API writes nothing to its own files.
COPY . /app/backend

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
# --proxy-headers: the scheme and client address come from X-Forwarded-* (Codespaces terminates
# TLS), but only from the subnets above, never `*`. --no-server-header: no "server: uvicorn".
# Shell form only to fill in the subnets; `exec` replaces the shell, so uvicorn gets the signals.
CMD ["sh", "-c", "trusted=\"$(python /usr/local/lib/compose_subnets.py)\" && exec uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"$trusted\" --no-server-header"]

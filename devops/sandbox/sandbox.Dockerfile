# The evaluation sandbox images (OPS-14): where AI-16 benchmarks, and later Claude Code / Codex runs,
# execute. DevOps-owned. devops/sandbox/README.md says what is isolated and how; compose.sandbox.yaml
# runs these images with the isolation settings (read-only root, tmpfs workdir, limits, internal
# network). Three targets:
#
#   sandbox         AI's code (ai/ at the commit devops/sandbox/sources.env pins) with its locked
#                   runtime dependencies. Runs the AI-16 harness: python -m evaluation.harness
#   sandbox-agents  the same plus the claude and codex CLIs, pinned by package-lock.json
#                   (ai/docs/ai/execution-recipes.md). Optional: built only when asked for
#   proxy           the allow-list egress proxy, the sandbox's only way out (proxy/egress_proxy.py)
#
# Build contexts (compose.sandbox.yaml):
#   .       devops/sandbox/ (filtered by sandbox.Dockerfile.dockerignore)
#   ai      the ai/ folder exported at the pinned commit (sandbox.sh build -> devops/sandbox/.build/ai)
#   docker  devops/docker/, for the hash-pinned build backend of the ai/ package
#
# Same base image, uv and package install as devops/docker/python.Dockerfile's `ai` target, minus the
# pgvector extra (the harness reads no database). Keep the pins in step with that file.

ARG PYTHON_IMAGE=python:3.11.17-slim-bookworm@sha256:f06d01d4ba3f8ad5af45a3ec87df19c1d317d8e8961edc0fabda61811af6f7cf
# The same Node image as devops/docker/web.Dockerfile. Only for the agents target.
ARG NODE_IMAGE=node:24.21.0-bookworm-slim@sha256:d6aa754f16b3197301076f047b5def2f02ea1dbbc2ca920407d46d7ec7f87b20

# ---------------------------------------------------------------- uv
FROM ${PYTHON_IMAGE} AS uv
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
ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

# ---------------------------------------------------------------- AI's locked dependencies, ai/ as a package
FROM uv AS deps
WORKDIR /app/ai
COPY --from=ai pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv set -eu; \
    uv export --locked --no-dev --no-emit-project \
      --format requirements-txt --output-file /tmp/ai-requirements.txt > /dev/null; \
    uv venv /app/.venv --python /usr/local/bin/python; \
    uv pip install --python /app/.venv/bin/python --require-hashes --no-deps \
      --requirement /tmp/ai-requirements.txt
# The editable `skillforge` package: a .pth file naming /app/ai (python.Dockerfile explains why
# editable). Built in a throwaway venv; the runtime venv never holds hatchling.
COPY --from=docker ai-build-requirements.txt /tmp/ai-build-requirements.txt
COPY --from=ai core/__init__.py core/__init__.py
COPY --from=ai evaluation/__init__.py evaluation/__init__.py
RUN --mount=type=cache,target=/root/.cache/uv set -eu; \
    uv venv /tmp/build --python /usr/local/bin/python; \
    uv pip install --python /tmp/build/bin/python --require-hashes --no-deps \
      --requirement /tmp/ai-build-requirements.txt; \
    mkdir -p /tmp/wheels; \
    /tmp/build/bin/python -c "import sys, hatchling.build as b; print(b.build_editable(sys.argv[1]))" /tmp/wheels; \
    uv pip install --python /app/.venv/bin/python --no-deps /tmp/wheels/*.whl; \
    rm -rf /tmp/build /tmp/wheels core evaluation; \
    uv pip check --python /app/.venv/bin/python

# ---------------------------------------------------------------- the egress proxy
FROM ${PYTHON_IMAGE} AS proxy
# Root-owned: readable, never writable, by the proxy user. (Not --chmod: it would also set the new
# folder to that mode, without the x bit.)
COPY proxy/egress_proxy.py proxy/allowlist.txt /opt/proxy/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10002:10002
EXPOSE 3128
CMD ["python", "/opt/proxy/egress_proxy.py", "--allowlist", "/opt/proxy/allowlist.txt"]

# ---------------------------------------------------------------- the sandbox
FROM ${PYTHON_IMAGE} AS sandbox
# The commit ai/ was exported from (sandbox.sh passes it; sources.env pins it). Recorded in the image.
ARG SANDBOX_AI_REF=unknown
LABEL org.skillforge.sandbox.ai-ref="${SANDBOX_AI_REF}"
ENV PATH=/app/.venv/bin:${PATH} \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    # Everything a run writes goes under /work, the tmpfs workdir (compose.sandbox.yaml).
    HOME=/work/home \
    TMPDIR=/work/tmp \
    XDG_CACHE_HOME=/work/tmp/cache \
    HF_HOME=/work/tmp/huggingface \
    # LiteLLM must not download its price map at import (ai/core sets it too).
    LITELLM_LOCAL_MODEL_COST_MAP=True \
    # Fake LLM mode unless a run asks for live (sandbox.sh live): the harness then refuses real calls.
    SKILLFORGE_LLM_BACKEND=fake
# No home folder, no shell login. The uid is fixed: compose's tmpfs for /work is created for it.
RUN groupadd --system --gid 10001 sandbox \
    && useradd --system --uid 10001 --gid sandbox --no-create-home --home-dir /work/home \
       --shell /usr/sbin/nologin sandbox \
    && printf '%s\n' "${SANDBOX_AI_REF}" > /etc/skillforge-sandbox-ai-ref
# AI's code and what it reads through its own folder (as python.Dockerfile's allow-list), root-owned:
# the sandbox user can read it, never change it.
WORKDIR /app/ai
COPY --from=ai core core
COPY --from=ai evaluation evaluation
COPY --from=ai prompts prompts
COPY --from=ai examples examples
COPY --from=ai ops ops
COPY --from=ai tests/fixtures tests/fixtures
COPY --from=ai pyproject.toml uv.lock ./
COPY --from=deps /app/.venv /app/.venv
COPY --chmod=0555 entrypoint.sh /opt/sandbox/entrypoint.sh
COPY checks/isolation_check.py checks/fake_harness.py /opt/sandbox/
# A run's own raw outputs never live in the image (the harness writes under --out, in /work).
RUN set -eu; \
    find /app/ai -name runs -type d -path '*/evaluation/*' -prune -exec rm -rf {} +; \
    python -c "import core.llm, evaluation.harness; print('ai/ importable from', core.llm.__file__)"
WORKDIR /work
USER 10001:10001
ENTRYPOINT ["/opt/sandbox/entrypoint.sh"]
CMD ["python", "-m", "evaluation.harness", "--help"]

# ---------------------------------------------------------------- the agent CLIs (build stage)
FROM ${NODE_IMAGE} AS agents-install
WORKDIR /opt/agents
COPY agents/package.json agents/package-lock.json ./
# Every tarball is checked against package-lock.json's hash. --ignore-scripts: no package code runs at
# install time. Claude Code's postinstall would only copy its platform's native binary over a stub;
# done here instead, explicitly.
RUN set -eu; \
    npm ci --ignore-scripts --no-audit --no-fund; \
    case "$(uname -m)" in \
      x86_64) platform=linux-x64 ;; \
      aarch64) platform=linux-arm64 ;; \
      *) echo "unsupported architecture" >&2; exit 1 ;; \
    esac; \
    native="node_modules/@anthropic-ai/claude-code-${platform}/claude"; \
    test -x "${native}"; \
    cp "${native}" node_modules/@anthropic-ai/claude-code/bin/claude.exe; \
    rm -rf node_modules/@anthropic-ai/claude-code-"${platform}"; \
    node_modules/@anthropic-ai/claude-code/bin/claude.exe --version; \
    node node_modules/@openai/codex/bin/codex.js --version

# ---------------------------------------------------------------- sandbox + agent CLIs
FROM sandbox AS sandbox-agents
COPY --from=agents-install /usr/local/bin/node /usr/local/bin/node
COPY --from=agents-install /opt/agents /opt/agents
USER root
RUN ln -s /opt/agents/node_modules/@anthropic-ai/claude-code/bin/claude.exe /usr/local/bin/claude \
    && ln -s /opt/agents/node_modules/@openai/codex/bin/codex.js /usr/local/bin/codex \
    && claude --version && codex --version \
    # The recipes (section 4): nothing may sit in Codex's system skills folder.
    && test ! -e /etc/codex/skills
USER 10001:10001
# No update checks, telemetry or error reports: the proxy would refuse them anyway (only the model API
# hosts are allowed), this just keeps the CLIs from trying.
ENV DISABLE_AUTOUPDATER=1 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
    DISABLE_TELEMETRY=1 \
    DISABLE_ERROR_REPORTING=1

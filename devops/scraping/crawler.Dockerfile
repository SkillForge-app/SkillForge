# The scraping images (OPS-09). DevOps-owned. Build context: the repo root, filtered by
# crawler.Dockerfile.dockerignore (an allow-list next to this file). Two targets:
#
#   crawler  Data Engineering's package (data/skillforge_data) and the libraries it imports, for the `crawler`,
#            `crawler-schedule` and `remove-url` services. Of AI's code, only `normalise_url` (ai/core/knowledge/
#            urls.py, copied unchanged, and pydantic): DE's adapter calls it for every URL. No Backend code, no
#            model, no LLM library and no model key (the egress proxy refuses the model hosts anyway).
#   proxy    the egress proxy and the S3 relay (standard library only), for `scraping-proxy` and
#            `scraping-s3-relay`.
#
# The same Python as python.Dockerfile, pinned by the same digest. Keep the two in step.
ARG PYTHON_IMAGE=python:3.11.17-slim-bookworm@sha256:f06d01d4ba3f8ad5af45a3ec87df19c1d317d8e8961edc0fabda61811af6f7cf

# ---------------------------------------------------------------- dependencies
FROM ${PYTHON_IMAGE} AS deps
COPY devops/scraping/requirements.txt /tmp/requirements.txt
# Every file checked against its sha256 in requirements.txt, wheels only (nothing is built), no dependency
# resolution at build time (--no-deps: requirements.txt is the whole set).
RUN set -eu; \
    python -m venv /opt/venv; \
    /opt/venv/bin/pip install --no-cache-dir --disable-pip-version-check --require-hashes --no-deps \
      --only-binary :all: --requirement /tmp/requirements.txt; \
    /opt/venv/bin/pip check

# ---------------------------------------------------------------- common runtime
FROM ${PYTHON_IMAGE} AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

# ---------------------------------------------------------------- proxy
FROM base AS proxy
# Root-owned: readable, never writable, by the proxy user.
COPY devops/scraping/proxy/egress_proxy.py devops/scraping/proxy/denylist.txt devops/scraping/proxy/relay.py /opt/proxy/
RUN chmod 0444 /opt/proxy/*
USER app
EXPOSE 3128
CMD ["python", "/opt/proxy/egress_proxy.py", "--denylist", "/opt/proxy/denylist.txt"]

# ---------------------------------------------------------------- crawler
FROM base AS crawler
ENV PATH=/opt/venv/bin:${PATH} \
    PYTHONPATH=/app/data:/app/ai
COPY --from=deps /opt/venv /opt/venv
# DE's package as a folder on PYTHONPATH, as its own tests use it (data/pyproject.toml: pythonpath ["."]).
COPY data/skillforge_data /app/data/skillforge_data
# AI's normalise_url: core/__init__.py and knowledge/urls.py as they are in ai/, and in place of AI's
# core/knowledge/__init__.py (which imports extraction, retrieval and core.llm) one that exports normalise_url only.
COPY ai/core/__init__.py /app/ai/core/__init__.py
COPY ai/core/knowledge/urls.py /app/ai/core/knowledge/urls.py
COPY devops/scraping/crawler/ai/knowledge__init__.py /app/ai/core/knowledge/__init__.py
COPY devops/scraping/crawler/schedule.py devops/scraping/checks/isolation_check.py /opt/scraping/
COPY --chmod=0555 devops/scraping/crawler/entrypoint.sh devops/scraping/crawler/remove-url.sh /opt/scraping/
# The deny-list of removed URLs (DE-13, remove-url): the named volume `scraping-deny-list` is mounted here. On its
# first mount Docker copies this folder into the empty volume, owner and empty file included, so the crawler (which
# refuses a missing file) and remove-url (uid 10001, the only writer) find it from the start.
RUN install -d -o 10001 -g 10001 -m 0755 /var/lib/skillforge/deny \
    && install -o 10001 -g 10001 -m 0644 /dev/null /var/lib/skillforge/deny/deny-list.txt
# Every module of DE's package must import with the libraries above. A module that starts importing a new
# library fails this build, not the crawler at night: add the library to requirements.in and regenerate.
# Then AI's normalise_url through DE's own adapter (check_ai_urls.py): AI's documented example, the refusal of a
# non-http(s) URL, and no model client in the image.
COPY devops/scraping/checks/check_ai_urls.py /tmp/check_ai_urls.py
RUN set -eu; \
    find /app/data /app/ai /opt/scraping \( -name __pycache__ -o -name '*.py[cod]' \) -prune -exec rm -rf {} +; \
    python -c "import importlib, pkgutil, skillforge_data as p; mods = [m.name for m in pkgutil.walk_packages(p.__path__, 'skillforge_data.')]; [importlib.import_module(m) for m in mods]; print(f'crawler image: {len(mods)} skillforge_data modules import')"; \
    python /tmp/check_ai_urls.py; \
    rm /tmp/check_ai_urls.py; \
    find /app/data /app/ai -name __pycache__ -prune -exec rm -rf {} +
WORKDIR /app/data
USER app
ENTRYPOINT ["/opt/scraping/entrypoint.sh"]
# The readiness check: database, object store and the way out (isolation_check.py --ready).
CMD ["python", "/opt/scraping/isolation_check.py", "--ready"]

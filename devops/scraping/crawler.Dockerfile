# The scraping images (OPS-09). DevOps-owned. Build context: the repo root, filtered by
# crawler.Dockerfile.dockerignore (an allow-list next to this file). Two targets:
#
#   crawler  Data Engineering's package (data/skillforge_data) and the three libraries it imports, for the
#            `crawler` and `crawler-schedule` services. No Backend or AI code, no model, no LLM library.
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
    PYTHONPATH=/app/data
COPY --from=deps /opt/venv /opt/venv
# DE's package as a folder on PYTHONPATH, as its own tests use it (data/pyproject.toml: pythonpath ["."]).
COPY data/skillforge_data /app/data/skillforge_data
COPY devops/scraping/crawler/schedule.py devops/scraping/checks/isolation_check.py /opt/scraping/
COPY --chmod=0555 devops/scraping/crawler/entrypoint.sh /opt/scraping/entrypoint.sh
# Every module of DE's package must import with the libraries above. A module that starts importing a new
# library fails this build, not the crawler at night: add the library to requirements.in and regenerate.
RUN set -eu; \
    find /app/data /opt/scraping \( -name __pycache__ -o -name '*.py[cod]' \) -prune -exec rm -rf {} +; \
    python -c "import importlib, pkgutil, skillforge_data as p; mods = [m.name for m in pkgutil.walk_packages(p.__path__, 'skillforge_data.')]; [importlib.import_module(m) for m in mods]; print(f'crawler image: {len(mods)} skillforge_data modules import')"; \
    find /app/data -name __pycache__ -prune -exec rm -rf {} +
WORKDIR /app/data
USER app
ENTRYPOINT ["/opt/scraping/entrypoint.sh"]
# The readiness check: database, object store and the way out (isolation_check.py --ready).
CMD ["python", "/opt/scraping/isolation_check.py", "--ready"]

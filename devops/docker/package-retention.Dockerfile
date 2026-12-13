# Package retention image (DevOps): devops/package-retention/package_retention.py on boto3 and psycopg, used by
# `package-retention` and `package-retention-schedule` in compose.package-retention.yaml.
# Build context: devops/package-retention/. Runs as a non-root user; no ports, no data.
#   docker compose -f compose.yaml -f compose.package-retention.yaml build package-retention

# The same pinned base as the API, worker and S3 tools images.
ARG PYTHON_IMAGE=python:3.11.17-slim-bookworm@sha256:f06d01d4ba3f8ad5af45a3ec87df19c1d317d8e8961edc0fabda61811af6f7cf

FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Every package and version is pinned by hash in requirements.txt; pip refuses anything else.
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin retention

COPY --chmod=0755 entrypoint.sh /app/entrypoint.sh
COPY --chmod=0644 package_retention.py /app/package_retention.py

USER 10001
WORKDIR /tmp
ENTRYPOINT ["/app/entrypoint.sh", "python", "/app/package_retention.py"]
CMD ["run"]

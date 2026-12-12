# S3 tools image (OPS-12), used by the `objectstore-init` service in compose.yaml (profile `objectstore`) and by
# devops/backup/*.sh: devops/objectstore/s3tool.py on boto3, the same client Data Engineering uses.
# Build context: devops/objectstore/. Runs as a non-root user; it has no ports and keeps no data.
#   docker compose --profile objectstore build objectstore-init

# The same pinned base as the API and worker images.
ARG PYTHON_IMAGE=python:3.11.17-slim-bookworm@sha256:f06d01d4ba3f8ad5af45a3ec87df19c1d317d8e8961edc0fabda61811af6f7cf

FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Every package and version is pinned by hash in requirements.txt; pip refuses anything else.
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin s3tools

COPY s3tool.py /app/s3tool.py

USER 10001
WORKDIR /tmp
ENTRYPOINT ["python", "/app/s3tool.py"]
CMD ["init"]

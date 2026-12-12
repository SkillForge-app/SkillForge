# The worker autoscaler image (OPS-20), used by devops/autoscale/compose.autoscale.yaml: the `autoscaler` service
# and the one-shot load generator `autoscale-load`. Build context: devops/autoscale/ (allow-list next to this file).
#   docker compose -f compose.yaml -f devops/autoscale/compose.autoscale.yaml build autoscaler
#
# The docker CLI and its compose plugin, copied as static binaries from the official docker:cli image, so the
# autoscaler runs `docker compose up --scale` exactly as a person would. Pinned by digest, released at least two
# weeks before this file (29.9.3, 13 Nov 2026; compose v5.7.1).
ARG DOCKER_CLI_IMAGE=docker:29.9.3-cli@sha256:5a7af0dcb0e46c803efe9b45371dd21cb500e5b4453250394ac6f06d49b6e6f1
# The same pinned base as the API, worker and s3tools images.
ARG PYTHON_IMAGE=python:3.11.17-slim-bookworm@sha256:f06d01d4ba3f8ad5af45a3ec87df19c1d317d8e8961edc0fabda61811af6f7cf

FROM ${DOCKER_CLI_IMAGE} AS dockercli

FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DOCKER_CONFIG=/tmp/docker

COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=dockercli /usr/local/libexec/docker/cli-plugins/docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose

# Every package and version is pinned by hash in requirements.txt; pip refuses anything else.
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin autoscale \
    && docker --version && docker compose version

COPY autoscaler.py loadgen.py graphs.py /app/

# Non-root by default: the load generator runs as this user. The autoscaler service sets `user: "0"` in the
# overlay, because the Docker socket belongs to root (README.md, "Trust boundary").
USER 10001
WORKDIR /tmp
ENTRYPOINT ["python", "/app/autoscaler.py"]

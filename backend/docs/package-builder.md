# BE-10: Package Builder and Object Storage

## Implemented Features

- Deterministic ZIP package generation.
- SHA-256 package checksum.
- Unsafe path and duplicate file validation.
- 20 MiB package size limit.
- S3-compatible object storage integration.
- PostgreSQL package metadata persistence.
- Automatic package creation by compilation workers.
- Presigned download URLs with 900-second expiration.
- Claude Code and Codex package support.

## Configuration

PACKAGE_STORAGE_ENABLED=false
S3_ENDPOINT
S3_ACCESS_KEY
S3_SECRET_KEY
S3_REGION=us-east-1

Enable PACKAGE_STORAGE_ENABLED only when object storage
is configured.

Never commit storage credentials.

## Storage Contract

Bucket: skillforge-packages

Current provisional object key:

<project_id>/<compilation_id>/<checksum>/package.zip

The checksum prevents different package contents from
sharing the same object key.

Final skill/version key mapping requires DE-03 and
registry integration.

## API

POST /api/v1/runs/{run_id}/download-link

Returns:

- package_id
- compilation_id
- download_url
- checksum
- size_bytes
- file_count
- expires_in
- expires_at

The existing ZIP download endpoint remains unchanged.

## Database

Migration: be10_packages

The packages table stores one package per compilation.

## Validation

- Package builder unit tests.
- Storage adapter tests with mocked S3.
- Package service tests.
- PostgreSQL worker integration tests.
- Claude Code and Codex compilation tests.
- HTTP endpoint tests.

## Pending Integration

- Live SeaweedFS upload and download verification.
- BE-04 authentication and ownership authorization.
- Final DE-03 object key agreement.
- Public-facing storage endpoint configuration.
- Orphan object cleanup and retention with DevOps.
- Alembic migration reconciliation during branch integration.

The download-link endpoint must not be exposed publicly
before authorization is implemented.

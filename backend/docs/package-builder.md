# BE-10: Package Builder and Object Storage

## Implemented Features

- Deterministic ZIP generation and SHA-256 checksums.
- Unsafe path and duplicate file validation.
- Maximum package size: 20 MiB (20971520 bytes).
- S3-compatible object storage.
- PostgreSQL compilation package metadata.
- Automatic package generation by compilation workers.
- Presigned download URLs with a 900-second expiration.
- Claude Code and Codex package support.
- Temporary storage failure retry handling.

## Configuration

PACKAGE_STORAGE_ENABLED=false
S3_ENDPOINT
S3_PUBLIC_ENDPOINT
S3_ACCESS_KEY
S3_SECRET_KEY
S3_REGION=us-east-1

S3_PUBLIC_ENDPOINT is optional and is used for signing
client-accessible download URLs.

Keep storage disabled in shared environments until
authorization and live storage validation are completed.

Never commit storage credentials or signed download URLs.

## Storage Contract

Bucket: skillforge-packages

Provisional compilation object key:

<project_id>/<compilation_id>/<checksum>/package.zip

The final published skill/version key requires
DE-03 agreement and BE-11 registry integration.

## API

POST /api/v1/runs/{run_id}/download-link

The endpoint requires an authenticated administrator.

Response fields:

- package_id
- compilation_id
- download_url
- checksum
- size_bytes
- file_count
- expires_in
- expires_at

Responses include Cache-Control: no-store.

The existing ZIP download endpoint remains unchanged.
Project ownership authorization is still required.

## Database

Compilation packages use the compilation_packages table.

The existing BE-02 packages registry table is preserved.

Migration: be10_packages
Final integration head: be10_merge_heads

Fresh database installation and existing database upgrade
were both validated successfully.

Alembic consistency checks passed.

## Validation

Integration baseline before final storage retry changes:

- Backend tests: 394 passed, 8 skipped, 0 failed.
- AI integration tests: 8 passed, 0 failed.
- AI commit tested: c852ceb.
- Combined environment: 156 compatible dependencies.
- PostgreSQL and Redis integration passed.
- Ruff, Mypy and OpenAPI checks passed.

AI integration used the real pipeline implementation
with a fake model gateway, not paid provider calls.

## Pending Integration

- Live SeaweedFS upload and signed download validation.
- Final project ownership authorization.
- Final DE-03 object key and size agreement.
- Storage endpoint configuration in deployment.
- Orphan object cleanup and retention with DevOps.
- Atomic object immutability verification.
- Claude Code live acceptance.
- Linux-specific worker timeout validation.
- Final CI and pull request approval.

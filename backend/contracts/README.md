# SkillForge OpenAPI Contract v1

## Overview

This directory contains the versioned OpenAPI contract
for the SkillForge Backend API.

## Contract Details

- OpenAPI specification: 3.1.0
- API version: v1
- API paths: 22
- API operations: 31
- Component schemas: 34

## Contract File

`openapi.v1.json`

This file is the reference contract for the currently
implemented backend endpoints and frontend client generation.

## Supported API Areas

- System and Health
- Projects
- Repositories
- SkillSpec Validation
- SkillSpec Versions
- Compilation Runs
- Artifact Downloads
- Design Runs
- Benchmark Tasks and Runs
- Benchmark Scorecards

## Error Responses

The contract documents the applicable HTTP error responses:

- 404: Resource not found
- 409: Resource conflict or invalid state
- 422: Request or domain validation error
- 503: Service temporarily unavailable

Validation error details may have different documented
structures depending on the endpoint.

## Artifact Downloads

Completed compilation runs return ZIP archives using:

- Content-Type: application/zip
- Content-Disposition: attachment

## Regenerate the Contract

Run the following command from the repository root
with the backend environment configured:

```bash
python -c "import json; from pathlib import Path; from backend.app.main import app; Path('backend/contracts/openapi.v1.json').write_text(json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + '\n', encoding='utf-8')"
```

## Contract Testing

```bash
python -m pytest backend/tests/test_openapi_contract.py -v
```

Contract tests verify:

- Contract file existence
- Synchronization with the FastAPI application
- OpenAPI specification version
- Unique operation IDs
- Health response schema
- ZIP download response
- Required API paths

## Frontend Integration

Frontend developers can use the OpenAPI contract
to generate a typed API client.

Frontend review and client generation verification
are required before final contract approval.

## Maintenance

Any change to API endpoints, request models,
response models, or documented errors must include
an updated contract and passing contract tests.

## Task Reference

BE-03: OpenAPI Contract v1
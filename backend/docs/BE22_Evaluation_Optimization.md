# BE-22 - Evaluation and Optimization API

## Authorization

- Authentication is required.
- Project owners can create and track their evaluation and optimization runs.
- Administrators can access all projects.
- Inaccessible project resources return HTTP 404.
- Internal benchmark endpoints remain admin-only.
- Live evaluation and custom benchmark configuration require admin access.

## Evaluation endpoints

- GET /api/v1/evaluations/tasks
- POST /api/v1/evaluations
- GET /api/v1/evaluations
- GET /api/v1/evaluations/{run_id}

The tasks endpoint exposes shared task metadata without internal configuration.

Evaluation creation requires task_id and spec_version_id.
The spec version must belong to an accessible project.

## Optimization endpoints

- POST /api/v1/optimizations
- GET /api/v1/optimizations
- GET /api/v1/optimizations/{run_id}

Optimization requires spec_version_id and evaluation_run_id.
The evaluation must belong to the same spec version.

The baseline must contain a compatible, fully completed AI-16 report,
consistent instruction hashes and matching execution mode.

## Run statuses

- queued
- running
- completed
- failed
- cancelled

Evaluation report statuses:

- completed
- completed_with_errors
- failed

A completed run may contain a completed_with_errors report.
Only fully completed reports are eligible for optimization.

## Result contracts

Evaluation results use the typed AI-16 report schema.
Optimization results contain typed candidate reports and AI-23 comparisons.

Legacy incompatible evaluation reports remain stored in the database.
The API returns report_data=null and report_available=false for these reports.

## Fake mode and promotion

Optimization currently supports fake mode only.

- mode: fake
- decision: baseline_retained
- promotion_allowed: false
- best_spec_version_id: null

Candidates are evaluated without automatically promoting a new spec version.
Fake results are not evidence of production model quality.

## Error responses

- 401: Authentication required.
- 403: Restricted evaluation operation.
- 404: Missing or inaccessible resource.
- 409: Invalid baseline or conflicting resource state.
- 422: Invalid request or applicable safety rejection.
- 429: Usage quota or budget exceeded.
- 503: Required service or worker unavailable.

Quota responses may include a Retry-After header.

## Integration limitations

Local integration uses Redis, PostgreSQL and controlled fake AI responses.
Production AI execution and live website acceptance require a configured
integration environment and appropriate user credentials.

## Live evaluation safety

- `EVALUATION_LIVE_ENABLED` defaults to `false`.
- Live evaluation requires explicit enablement and admin authorization.
- Both evaluation and legacy benchmark endpoints enforce this setting.
- The benchmark worker independently rejects disabled live jobs.
- Fake evaluation remains available.
- Live optimization remains disabled.

## Optimization queue timeout

- Optimization uses the existing skills queue.
- The default optimization job timeout is 300 seconds.
- The timeout is configurable through OPTIMIZATION_JOB_TIMEOUT_SECONDS.
- The reduced timeout limits prolonged worker occupation.
- Dedicated queue isolation may be introduced with DevOps support.

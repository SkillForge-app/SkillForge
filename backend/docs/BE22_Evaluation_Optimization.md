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

## AI-23 candidate integration

- Candidate generation consumes CandidateResult(spec, safety).
- AI performs candidate screening once during generation.
- Unchanged candidates reuse AI safety clearance.
- Backend moderation and blocklist checks remain enforced.
- Individual safety rejections are recorded in candidate results.
- Safety service unavailability fails the optimization run.
- Generation and evaluation share the run budget context.
- Budget exhaustion prevents further candidate evaluation.
- Budget-exhausted reports are not submitted for comparison.
- AI comparison status, reasons and critical items are exposed without
  recalculating the AI decision.
- Accepted and rejected candidates have distinct result contracts.
- Provider failures use provider_unavailable in v1; HTTP 429 is not classified separately.
- Live optimization and automatic promotion remain disabled.
- AI-23 dependency: merged PR #107, commit 3b637e56d0f7f2a483d9c33f2cdcde7e8c1df0c1.

### Typed comparison reasons

- Comparison reasons use a discriminated union keyed by `code`.
- All 12 reason codes match the AI-23 comparison implementation at 3b637e56d0f7f2a483d9c33f2cdcde7e8c1df0c1.
- The same schema is used in comparison results and optimization summaries.
- Invalid calibration label values are preserved as returned by AI.
- Backend does not recompute comparison decisions.
- Frontend can narrow reason types using the code discriminator.

### AI-16 spend and model attribution

- Evaluation reports expose typed spend and models_answered fields.
- Older reports may omit these fields for backward compatibility.
- Backend preserves the AI-reported spend and answering-model counts.
- Integration verification uses Fake AI only.

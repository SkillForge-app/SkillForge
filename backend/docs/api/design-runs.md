# Frontend skill creation flow

All endpoints use the /api/v1 prefix.

## Recommended workflow

1. Select or create a project.
2. POST /design-runs with project_id, request and targets.
3. Store the returned design run ID.
4. If needs_input, submit answers to the same run.
5. Track progress using SSE or polling.
6. When completed, read spec_version_id.
7. POST /runs to compile the selected specification.

## Identifier mapping

- project_id: project identifier.
- DesignRunResponse.id: design run identifier.
- spec_version_id: generated specification identifier.
- Compilation run ID: separate compilation identifier.
- request_id: standalone skill request identifier.

Skill Requests and Design Runs are independent workflows.
There is no supported request_id handoff.
Do not call both creation endpoints for the same request.

## Design endpoints

- POST /design-runs
- GET /design-runs/{run_id}
- POST /design-runs/{run_id}/answers
- GET /design-runs/{run_id}/events
- GET /projects/{project_id}/design-runs (newest first)

Creation performs analysis and safety screening before queueing.
HTTP 202 returns queued or needs_input.

Submit clarification answers to the same design run.
Questions may be omitted or answered with null.
Duplicate or unknown question IDs return HTTP 422.
A run not waiting for answers returns HTTP 409.

## Status handling

- queued: wait for execution.
- running: display progress.
- needs_input: display questions.
- completed: read spec_version_id. The validated SkillSpec
  and completed status are committed atomically.
- blocked: display the safe user message.
- retry_later: offer a new attempt.
- failed: display user_message and relevant issues.

Safety rejection can return HTTP 422 before run creation.
A run blocked at a later stage may retain its original request text.
Blocked, failed and retry_later runs do not produce a new spec version.
HTTP 429 indicates quota or budget limits.
HTTP 503 indicates temporary service unavailability.

## SSE progress

GET /design-runs/{run_id}/events

Bearer authentication is required.
Use streaming fetch with authorization headers.
Last-Event-ID supports resuming the stream.
Invalid or negative cursors return HTTP 400.
Polling remains available as a fallback.
Progress events contain step, stage, attempt and message.
The run response also exposes usage, issues and version_number.

## Compilation and download

POST /runs starts a separate compilation run.
Provide project_id, spec_version_id and target_platform.

Track compilation using GET /runs/{run_id}.

Download endpoints:

- GET /runs/{run_id}/download
- POST /runs/{run_id}/download-link

## API contract

Use backend/contracts/openapi.v1.json for exact schemas.
The public documentation copy is backend/docs/api/openapi.json.

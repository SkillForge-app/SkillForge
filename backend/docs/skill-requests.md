# BE-05: Skill Request Endpoints

## Endpoints

- POST /api/v1/skills/requests
- GET /api/v1/skills/requests/{request_id}
- POST /api/v1/skills/requests/{request_id}/answers

## Authentication

Bearer access token required.
Users can only access their own requests.

## Workflow

1. Submit a skill description and target platforms.
2. Analyze the request through the AI pipeline.
3. Store clarification questions in PostgreSQL.
4. Submit answers and clarify the request.
5. Mark the request as ready.

## Statuses

- needs_input
- ready

## Errors

- 401: Authentication required.
- 404: Request not found or not owned.
- 409: Invalid request state.
- 422: Invalid input or answers.
- 502: Invalid AI response.
- 503: AI service unavailable.

## Persistence

Requests, targets, analysis, questions and answers
are stored in PostgreSQL.

## Testing

14 integration tests passed using PostgreSQL
and a scripted AI pipeline.

Live AI integration and downstream job execution
require separate verification.

## Relationship to Design Runs

Skill Requests provide standalone analysis and clarification.

For end-to-end frontend creation, use POST /api/v1/design-runs.

Do not create a Skill Request before a Design Run for the
same request. There is no supported request_id handoff.

See [Frontend creation flow](api/design-runs.md).

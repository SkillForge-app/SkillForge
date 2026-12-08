# BE-13: Usage Limits and Rate Limits

## Configuration

- USER_REQUESTS_PER_MINUTE=5
- USER_REQUESTS_PER_DAY=30
- USER_SKILL_BUDGET_USD=0.50
- REDIS_URL=redis://127.0.0.1:6379/0

All limits are configurable.
Default values are proposed deployment settings.

## Implementation

- Atomic Redis per-user quotas.
- Shared counters across API processes.
- Concurrent request protection.
- HTTP 429 and Retry-After for request quotas.
- HTTP 503 when the quota service is unavailable.
- Skill request, design run and benchmark admission limits.
- AI-02 skill budget integration.
- Persistent cumulative reported skill request cost.
- Benchmark worker budget capped by backend and AI limits.
- OpenAPI contracts updated.

## Integration Notes

- AI-02 remains the source of model usage information.
- Unknown model costs cannot currently be distinguished
  from zero in aggregated AI usage.
- In-flight model calls may exceed the configured budget.
- This is not a hard aggregate daily monetary spending cap.
- Daily request quota uses a 24-hour window starting
  with the first accepted request.
- Project ownership integration requires BE-17.
- Full frontend and deployment verification remain pending.

## Frontend

Handle HTTP 429 with the response detail.
Use Retry-After when present.
For asynchronous design runs, display budget_exceeded
and the supplied user_message.

## Dependencies

AI-02: locally verified with the fake gateway.
Production integration and CI approval remain pending.

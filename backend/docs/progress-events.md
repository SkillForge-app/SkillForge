# BE-08: Progress Events (SSE)

## Endpoint

GET /api/v1/design-runs/{run_id}/events

Content-Type: text/event-stream

## Features

- Real-time persisted progress updates.
- Ordered progress event IDs.
- Reconnection using Last-Event-ID.
- Heartbeat every 15 seconds when idle.
- Database polling every 0.5 seconds.
- Client disconnection handling.
- No additional dependencies.

## Event types

- progress: Pipeline progress update.
- status: Current run status and step.
- done: Final snapshot or clarification pause.
- reset: Invalid or expired progress cursor.
- run_error: Design run no longer exists.

## Frontend integration

Use EventSource to subscribe to the endpoint.
Close the connection when receiving a done event.
For needs_input, submit answers and reconnect.
Use event IDs to avoid duplicate progress updates.

## Validation

- Ruff: passed.
- Mypy: 52 source files passed.
- SSE tests: 11 passed.
- Backend suite: 227 passed, 2 skipped.

## Limitations

- Progress history retains the first 200 events.
- HTTP endpoint tests use mocked database snapshots.
- Browser and staging integration remain pending.
- Access control must follow the final authentication contract.

## Job retry policy

- Design and benchmark RQ jobs do not automatically retry
  after AI execution starts.
- This prevents duplicate paid LLM requests and duplicate costs.
- Transient initialization failures may be retried before
  AI execution begins.
- Compilation jobs retain their configurable retry policy
  and capped backoff.
- SSE reconnection resumes event delivery; it does not
  restart the AI execution.
- Design jobs have a configurable timeout of 900 seconds
  by default.
- Benchmark jobs have a configurable timeout of 1800 seconds
  by default, pending DevOps performance validation.

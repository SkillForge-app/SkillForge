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

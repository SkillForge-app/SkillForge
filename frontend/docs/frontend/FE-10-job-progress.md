# FE-10 â€” Generation progress

**Status:** Design Runs flow confirmed by Backend; SSE client implemented; persisted questions/answers and live Codespaces verification remain.<br>
**Route:** `/skills/jobs/[jobId]`

## Implemented

- Loads `GET /api/v1/design-runs/{run_id}` through the typed `designRunsApi` client and same-origin `/api` rewrite.
- Opens `GET /api/v1/design-runs/{run_id}/events` through the same-origin `/api` rewrite while the Design Run is `queued` or `running`.
- Receives `progress`, `status`, `done`, `reset`, and `run_error` events. Progress is ordered and deduplicated by SSE event ID; `reset` clears the cursor-backed list before replay.
- Leaves the native `EventSource` open on transient network errors so the browser reconnects with `Last-Event-ID`.
- Refreshes `GET /api/v1/design-runs/{run_id}` on `status` and `done`; the returned Design Run status remains authoritative for completion and failure.
- Closes the stream when the run needs input or reaches a final status.
- Uses the Design Run `status` as the source of truth for completion and failure. Progress events only describe steps and stages.
- Shows only step/stage labels that the AI contract defines; does not display invented percentages, ETAs, source links, or raw AI event messages.
- Handles fetch/contract errors with a manual reload action and does not change the run on the server.
- Treats `retry_later` as a finished attempt and offers a new request rather than retrying the same run ID.
- Shows a safe fallback when a `needs_input` run has no questions, rather than rendering an empty form.
- Shows the Backend-provided `user_message` when available and never exposes `error_code`.

## Contract boundary

Backend confirms this flow uses Design Runs, not Skill Requests. The user must select or create a Project first; questions and answers are stored on the same Design Run, skips use `text: null`, and answering continues the same `run_id`. The current OpenAPI snapshot includes the SSE route; the browser uses native `EventSource` for it. The status endpoint remains the source of truth; the UI checks known values and handles unknown statuses safely.

The screen currently displays the number of questions for `needs_input`; wiring those questions to the real answer flow belongs to the questions task/contract. Recovery for failed or blocked runs starts a new request. AI's updated contract in PR #45 adds `SkillSpec.sources[]` to successful design output when retrieved passages are cited. Sources are not progress events, so this page does not show them while generation is running. They can be shown with the saved spec after the version data is loaded; an empty knowledge index returns `sources: []` and a `knowledge_unavailable` warning.

## Remaining integration check

- Verify event reception, ordering, native reconnect with `Last-Event-ID`, and pipeline states against a running BE-08 service in Codespaces/staging. Unit tests mock EventSource and cannot prove the browser's reconnect header reaches the real server.
- Confirm the end-to-end Codespaces demo against the current Backend service.
- Connect the `needs_input` state to the Design Run's persisted questions and answer-submission flow, preserving the same `run_id` and encoding skipped questions as `text: null`.
- Ensure the create-skill flow selects or creates a Project before creating its Design Run.


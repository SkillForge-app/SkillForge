# FE-21 â€” Analytics events

**Status:** Frontend preparation only. DE-12 v5 is proposed but not merged or applied; Frontend and Backend review approvals are required.

## Proposed DE-12 v5 contract

- v5 is intended to replace earlier drafts. It will include JSON Schemas for the five events: `skill_request_started`, `skill_request_completed`, `skill_request_failed`, `skill_package_downloaded`, and `skill_rated`.
- `skill_taken_down` is not part of the contract.
- `schema_version` starts at `1` for every event. Within a version, only optional fields may be added; renaming, removing, or changing a field's type requires a new version. Keep sending the old version until all consumers migrate.
- `skill_request_*` events carry a non-empty, duplicate-free `platforms[]`; download and rating events carry one `platform`. Supported values are `claude_code`, `codex`, `chatgpt`, and `generic`.
- `skill_request_started` is written by the API. The execution worker writes `skill_request_completed` and `skill_request_failed` through Backend's shared writer with `source = worker`.
- `budget_exceeded` is `skill_request_failed` with `failure_code = budget_exceeded`. It may include `cost_usd` for spend up to the stop point when known.
- `cost_usd` is LLM cost only, in USD to six decimal places. Include it once on `skill_request_completed`, omit it if the price is unknown, and report it as the total request cost rather than splitting it by platform.
- `actor_key` is HMAC-SHA256 of `internal_user_id`; the secret stays with Backend. Retries reuse both `event_id` and `occurred_at`.
- Proposed retention is 13 months for raw events and 24 months for aggregates without `actor_key`. On account deletion, Backend computes the actor key and removes matching events within 30 days. Secret rotation makes old events un-linkable.
- These are contract and retention decisions, not confirmation that event writing, retention, or deletion is implemented. Do not make user-facing retention or deletion promises until the operational behavior is verified.

## Frontend preparation

- Typed command builders exist for `skill_package_downloaded` and `skill_rated`; they create allowlisted commands only. They do not send, persist, or log events.
- The builders accept a UUID `request_id` and one `platform` (`claude_code`, `codex`, `chatgpt`, or `generic`); the rating builder also accepts an integer from 1 to 5. They do not create request-lifecycle events, whose `platforms[]` are owned by the Backend API.
- The API event writer owns envelope fields such as `event_id`, `schema_version`, `occurred_at`, `source`, and `actor_key`.
- Builders do not accept request text, personal data, file contents, or written feedback.
- Do not send events or connect analytics calls until the v5 contract PR is merged and Backend publishes the relevant successful download/rating business API operations.

## Remaining integration gates

- Review the v5 PR and its five JSON Schemas; Frontend and Backend approval are required before application.
- Confirm Backend download/rating operations and that each event is written only after its business operation succeeds.
- Validate the final contract against the generated/contract-verified event types before wiring the commands.

After the contract is merged, replace draft types with generated or contract-verified types, connect the commands to the business operations, and verify event timing against successful responses.


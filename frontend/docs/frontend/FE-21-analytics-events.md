# FE-21 — Analytics events

**Status:** Frontend preparation only. DE-12 is a proposal; its contract has not been approved, implemented, or tested.

## Confirmed direction from Data Engineering

- The proposal has five events: `skill_request_started`, `skill_request_completed`, `skill_request_failed`, `skill_package_downloaded`, and `skill_rated`.
- `skill_taken_down` is not part of the contract.
- `cost_usd` is the LLM cost only, in USD to six decimal places. Record it once on `skill_request_completed`; omit it when the model price is unknown rather than sending zero. Report it as a total, not split by platform.
- Data provisionally accepts `platforms[]` on the `skill_request_*` lifecycle events. Backend still needs to decide whether a multi-platform request creates one shared package or a package per platform; Data will finalize the contract after that answer.
- `skill_request_started` is written by the API. The Frontend may initiate `skill_package_downloaded` and `skill_rated` through their successful business API operations. Ownership of `skill_request_completed` and `skill_request_failed` remains open between Backend and the worker/service.
- Analytics retention and deletion are not approved. The anonymous `actor_key` and event schema remain a design, not an implemented feature.

## Frontend preparation

- Typed command builders exist for `skill_package_downloaded` and `skill_rated`; they create allowlisted commands only. They do not send, persist, or log events.
- The builders accept a UUID `request_id`, one `platform` (`claude_code` or `codex`), and an integer rating from 1 to 5. These are UI-side command inputs, not the final DE-12 event envelope.
- The API event writer owns envelope fields such as `event_id`, `schema_version`, `occurred_at`, `source`, and `actor_key`.
- Builders do not accept request text, personal data, file contents, or written feedback.
- Do not connect analytics calls until the contract-change PR is merged and Backend publishes the relevant business API operations.

## Still open

- Backend's package behavior for a multi-platform request, which determines the final `platforms[]` semantics.
- The producer for completed/failed events and whether failed requests record any known LLM cost.
- The event behavior for `budget_exceeded` and the event writer ownership.
- Backend operations and payloads for successful package download and saved rating, including confirmation that each operation writes its event only after success.
- Retention and user-event deletion policy. Do not add these as privacy promises.

After the contract is merged, replace draft types with generated or contract-verified types, connect the commands to the business operations, and verify the event timing against successful responses.

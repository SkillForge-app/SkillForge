# FE-21 — Analytics events

**Status:** The DE-12 v1 contract is final and merged in #153, #170, and #231. The Frontend does not send analytics events. Backend writes the request lifecycle, download, and rating events through the business API and worker.

## Final contract relevant to Frontend

- The five event names are `skill_request_started`, `skill_request_completed`, `skill_request_failed`, `skill_package_downloaded`, and `skill_rated`. There is no `skill_taken_down` event.
- Request lifecycle events use `platforms[]`; download and rating events refer to a skill version.
- `skill_package_downloaded` properties require `skill_id` (UUID) and `skill_version` (integer, starting at 1). Its `request_id` is optional and, when present, is `skill_requests.id` (not `design_runs.id`). The event's `platform` is required.
- `skill_rated` properties require `skill_id`, `skill_version`, and an integer `rating` from 1 to 5. Its `request_id` is optional and has the same meaning. The rating is for the skill version as a whole, so the event's `platform` is optional.
- Event payloads do not contain request text, comments, or other free text. `cost_usd` is only relevant to request lifecycle events and remains a decimal string.

## Event ownership and Frontend behavior

- Backend writes `skill_package_downloaded` and `skill_rated` from the successful download and rating business endpoints. The API and worker own their event envelope and fields, including `event_id`, `occurred_at`, `producer`, `source`, and `actor_key`.
- The event writer is a `SECURITY DEFINER` function. Backend and worker roles can execute it; application roles do not get direct table `INSERT`.
- If event recording fails, the business operation still succeeds. Backend owns retries and must reuse the same `event_id` and `occurred_at`.
- The browser must not emit or retry these events independently. The Frontend calls the business operation and displays its result; it does not call an analytics event endpoint or write event rows.
- No generated Frontend analytics event types or client event builders are needed for this contract. If the ownership model changes, update this document and review a contract change first.

## Retention and deletion

- The agreed policy is 13 months for raw events and 24 months for aggregates without `actor_key`.
- On account deletion, the policy is to delete the user's raw events within 30 days. The policy is agreed; this does not claim the deletion mechanism is implemented or verified.
- The DE-12 document says the analytics table is not applied yet and its migration belongs to Backend. Do not describe retention or deletion as operational, or make public-facing promises, until Backend confirms the deployed behavior.

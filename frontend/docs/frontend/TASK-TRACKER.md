# SkillForge Frontend Task Tracker

## FE-10 â€” Generation progress

- **Status:** `partial` â€” live polling now uses generated API types; questions flow and Codespaces verification remain.
- **Code:** `/skills/jobs/[jobId]`
- **Implemented:** Fetches `GET /api/v1/design-runs/{run_id}` through typed `designRunsApi` and the `/api` same-origin rewrite; streams only while status is `queued` or `running`. The Backend status decides the outcome; event entries only describe steps/stages.
- **Contract:** No SSE endpoint is available. `retry_later` ends the current attempt. Missing questions in `needs_input` show a safe fallback. Fake sources and local preview state were removed.
- **Validation:** `npm.cmd run api:generate` and `npm.cmd run typecheck` passed after importing Backend's `be-03-openapi-contract` snapshot; tests were not run.
- **Remaining:** Connect `needs_input` to persisted analysis questions and answer submission; verify against the Codespaces demo.

## FE-11 â€” SkillSpec review and edit

- **Status:** UI prepared; current OpenAPI paths and generated request/response types are available. Wire validation and version operations next.
- **Contract behavior:** Validation errors block version creation; warnings do not. Saving creates a new version because no update-existing-version endpoint exists.
- **AI dependency:** AI confirmed SkillSpec v0.2 is frozen on `main`; keep the frontend schema copy aligned and do not edit AI examples.
- **Details:** `FE-11-skillspec-review.md`.

## FE-17 â€” Loading, empty, and error states

- **Status:** `completed`
- **Implemented:** Loading, route error, global error, 404, library empty, and my-skills empty states verified.
- **Tests:** 4 FE-17 route-state Vitest tests pass, including axe checks.
- **Validation:** TypeScript, ESLint, and production build pass.
- **Mock data:** Existing list previews remain fixtures until registry/user APIs are available.

## FE-18 â€” Accessibility

- **Status:** `completed`
- **Implemented:** Skip navigation; mobile navigation dialog with focus containment, Escape close, and focus restoration; RTL-aware skill-detail tabs with arrow/Home/End navigation and roving focus; accessible form labels, descriptions, legends, and validation announcements; corrected contrast and accessible legal-home link name.
- **Tests:** `npm.cmd run test --workspace @skillforge/web` passed (3 files, 14 tests), including keyboard, dialog, tab, accessible-name, form-error, axe, and theme-token contrast checks.
- **Validation:** `npm.cmd run lint --workspace @skillforge/web`, `npm.cmd run typecheck --workspace @skillforge/web`, `npm.cmd run build`, and targeted Prettier check passed. Browser axe checks reported no WCAG 2/2.1 A/AA-tagged violations on 18 routes in light and dark themes; the open mobile dialog also passed axe.
- **Screen readers:** Roles, names, descriptions, and landmarks were checked in the browser accessibility tree and automated tests. A live NVDA/VoiceOver/JAWS speech-output session was unavailable in this environment.
- **Dependencies:** None.
- **Next:** FE-19 awaits Codespaces acceptance verification; DevOps has supplied the startup flow.

## FE-19

- **Status:** Pending Codespaces acceptance verification; DevOps has supplied the demo startup flow.
- **Next:** Start `bash devops/demo/demo.sh`, verify the app on port 3000, and record the per-Codespace URL.

## FE-20 â€” Performance and SEO

- **Status:** `partial` â€” local production build verified; deployed-app verification needs an active Codespaces demo.
- **Implemented:** Global and dynamic metadata, canonical URLs, sitemap, robots, and a production-mode Lighthouse report.
- **Lighthouse:** Lighthouse 13.6.0 on the production-mode standalone app (static assets copied as in `devops/docker/web.Dockerfile`): mobile homepage Performance 97, Accessibility 100, Best Practices 100, SEO 100; desktop homepage 100 in all four categories. Mobile library and skill detail pages scored 100 in all four categories. Mobile home LCP 2.5s, TBT 90ms, CLS 0; library/detail LCP 0.9s and CLS 0.
- **Report:** `FE-20-lighthouse-home-mobile.html` (mobile homepage report).
- **Environment:** DevOps confirmed the demo runs in GitHub Codespaces, with a new URL for each Codespace. The old `skillforge.app` domain is unrelated and is not an acceptance target.
- **Next:** Complete deployed FE-20 verification against the active Codespaces URL.

## FE-21 â€” Analytics events

- **Status:** `partial` â€” safe command builders match the DE-12 v5 proposal; the contract is not merged, and no events may be sent yet.
- **Implemented:** Typed payload builders for successful package-download and saved-rating events accept one platform from `claude_code`, `codex`, `chatgpt`, and `generic`; they only allow `request_id`, `platform`, and the 1â€“5 integer rating, and do not send, persist, or log anything.
- **Ownership:** Request lifecycle events use `platforms[]`; the API writes `started`, and the execution worker writes `completed`/`failed` via Backend's shared writer. Frontend builders cover only single-platform download/rating events after successful business operations.
- **Validation:** Focused tests cover allowlisted payload fields, UUID request IDs, and rating bounds.
- **Dependencies:** DE-12 v5 PR with five JSON Schemas and Frontend/Backend approvals; Backend download/rating operations. Do not emit events before the contract is merged.
- **Details:** `FE-21-analytics-events.md`.

## FE-22 â€” Legal pages

- **Status:** `partial` â€” privacy draft revised from Data's 2 Dec feedback; Backend and DevOps confirmations remain open.
- **Implemented:** Terms, privacy, source/scraping policy, legal navigation, and persisted cookie consent.
- **Privacy changes:** Clarifies pseudonymous HMAC `actor_key`; adds stored `design_runs.request_text` and lack of retention/deletion policy; qualifies 30/90-day data-retention targets; removes unconfirmed claims about Telegram and Prometheus.
- **Tests:** Not run for this copy update.
- **Remaining:** Confirm account/request deletion with Backend; event schema/retention and cleanup jobs with Data; telemetry details with DevOps; select public contact/removal flow before adding public-page collection details.
- **Details:** `FE-22-legal-pages.md`.

## FE-23 â€” Frontend error monitoring

- **Status:** `partial` â€” approach agreed with DevOps; Codespaces log verification remains.
- **Implemented:** Error pages show a generic message and opaque digest; no third-party Frontend tracker or source-map upload is planned for the demo.
- **Logging:** Server errors go to Next.js process output collected by the demo stack. Prometheus/Grafana/Telegram cover Backend and AI, not browser errors.
- **Next:** Trigger a controlled server error in the Codespaces demo and confirm the collected output and safe page state.
- **Details:** `FE-23-error-monitoring.md`.

## FE-24 â€” Security headers and same-origin API proxy

- **Status:** `partial` â€” Next.js configuration is prepared; Codespaces acceptance remains.
- **Implemented:** Production security headers and `/api/*` rewrite to the API service; browser calls use same-origin routing.
- **Next:** Verify headers, web health, successful API proxying, and that the API is not exposed directly from outside the Codespace.
- **Details:** `FE-24-security-headers.md`.

## FE-25 / FE-26 â€” Evaluation and optimization API preparation

- **FE-25 status:** API types and typed client methods match Backend PR #111 head `4680782`. `EvaluationReport` includes optional, nullable `max_cost_usd`, `spend`, and `models_answered` fields for backwards compatibility. `spend` exposes `max_cost_usd`, `spent_usd`, `stopped_at_cap`, and `stop_reason`; per-model successful-call counts are keyed by `answer`/`judge`. No evaluation screen or live run has been integrated yet.
- **FE-26 status:** API types and typed client methods match Backend PR #111 head `4680782`. Optimization candidates are a discriminated accepted/rejected union; candidate safety, comparison status, typed comparison reasons, and critical-item comparisons are represented in the generated types. `CalibrationLabelsReason.labels` is `unknown` and must be treated as such. Keep the screen deferred until AI-23 in PR #107 and its calibration-dependent result states are finalized.
- **Contract follow-up:** Reason schemas are now typed discriminated unions on both `OptimizationComparison.reasons` and `CandidateComparisonSummary.reasons`; the `labels` value remains intentionally unknown. Evaluation `summary`/`gates`/`usage` and optimization `config`/`usage`/candidate `spec_data` also remain generic objects; don't rely on their internal fields yet.
- **Integration blockers:** PR #111 is still a draft against `Backend`; AI dependencies and authenticated session wiring must be available before live evaluation/optimization testing. Evaluation polling uses the run GET endpoint; no Evaluation/Optimization SSE endpoint is defined.
- **Display rule:** When calibration has not passed, FE-25 must label reported scores â€œnot yet checked against human reviewers.â€

## Remaining external blockers

- **FE-19 / FE-20 / FE-23 / FE-24:** DevOps supplied the Codespaces demo flow; acceptance checks still need to run in an active Codespace.


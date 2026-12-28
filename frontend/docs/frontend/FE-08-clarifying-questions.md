# FE-08 â€” Clarifying questions

**Status:** AI-05 question contract confirmed; Design Run answer persistence/resume contract confirmed. UI still needs integration
**Route:** Questions continue within the Design Run at `/skills/jobs/[jobId]`

## Frontend work completed

- Added a responsive, Arabic-first one-question-at-a-time flow.
- Supports single choice, multiple choice, and free-text question presentations in the UI.
- Keeps entered answers while moving back and forward, permits skipping, and shows local required-answer feedback.
- Shows the request ID and a clear preview state after the final step.

## Contract boundary

AI-05 is final: question IDs are `q1` through `q5`; each question has text from 1 to 200 characters in the request language and an `about` enum; one round contains 3 to 5 questions. An answer is 1 to 500 characters. Every question can be skipped with `text: null` or by omitting it; an empty answers array skips all questions. The AI examples are under `frontend-contract/examples/` on the AI branch.

Backend confirms the frontend flow uses Design Runs, not Skill Requests: create/select a Project first; questions and answers are saved and restored on the same Design Run; submit skips as `text: null`; and continue the same `run_id` rather than creating a new request.

The current UI still uses local preview fixtures and does not yet submit or restore answers. FE-08 is complete when real Design Run questions render and answers/skips persist and resume through the same run.


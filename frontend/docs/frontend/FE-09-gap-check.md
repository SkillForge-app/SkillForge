# FE-09 — Gap-check result

**Status:** wired to the API (P0-6)
**Route:** `/skills/requests/[requestId]/match`

## Flow

- `/skills/new` creates every Design Run with `gap_check_enabled: true`. After analysis (and after
  the clarifying answers), Backend stops the run in `awaiting_decision` and stores the gap check.
- The job page (`/skills/jobs/[jobId]`) handles `awaiting_decision` through `lib/gap-check.ts`:
  - `GET /design-runs/{id}/gap-check` has real candidates: it opens the match page.
  - Otherwise it posts `POST /design-runs/{id}/decision` with `{"action": "generate"}` at once and
    goes on showing progress. No extra click and no "not available" screen. The reason is logged
    with `console.info` only. This covers:
    - verdict `new` (no match close enough; an empty registry always gives this);
    - 503: the gap check is unavailable (always in Backend fake mode, or when embeddings fail);
    - 409: not ready, not enabled, or stale (a matched skill was taken down since the check).
  - A 409 on the decision itself means the run was already decided: the page just follows it.
- Real candidates: the verdict is `exists` or `similar`, and only the matches at or above
  `similar_threshold` are shown. The check always returns its top k, so a `new` verdict can still
  carry weak matches; those are not offered.

## Match page actions

- **Use this skill:** `{"action": "use_existing", "skill_id", "version_id"}`, then
  `/library/{skill_id}`. Backend copies the library version's spec into the user's project and
  completes the run.
- **Customize:** an inline form edits the skill's name (`skill.title`, at most 80 characters) and
  description (`skill.summary`, at most 300). It posts
  `{"action": "customize", "skill_id", "version_id", "spec"}` with the rest of the library spec
  unchanged, then opens the job's result page, which packages the saved spec version.
- **Create a new skill:** `{"action": "generate"}`, then the job page.
- Failures use `lib/api/errors.ts` (contexts `load_gap_check` and `decision`); a spec refused by
  the safety screen shows the safety block panel. Backend's English `detail` is never shown.
- Opened directly for a run that is not in `awaiting_decision`, the page follows the job page.

## Tests

- `test/gap-match.test.tsx`: candidates rule, no matches / 503 / 409 auto-generate, match page
  shown for candidates, each decision's body, reuse to the library skill, 409 on a decision.
- `e2e/gap-match.e2e.ts`: 503 auto-continue on the job page; candidate, reuse, library page.

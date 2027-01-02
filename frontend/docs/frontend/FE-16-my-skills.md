# FE-16 — My skills

**Status:** Connected to the API: the user's wizard work and their Registry skills
**Route:** `/my/skills`

## What the page shows

- **Requests:** `GET /projects`, then `GET /projects/{id}/design-runs` for the newest 20 projects. Each project with a design run is a card with its latest run's status and next step:

  | Run status                         | Next step      |
  | ---------------------------------- | -------------- |
  | `queued`, `running`                | Progress page  |
  | `needs_input`                      | Questions page |
  | `completed`                        | Result page    |
  | `blocked`, `failed`, `retry_later` | Progress page  |
  | `awaiting_decision`                | No action yet  |

  Projects without a design run are hidden. They still count toward the 20.

- **Library skills:** `GET /registry/skills/mine`, with local search and a visibility filter. The section is hidden when the user has none.
- Each list has its own loading, error and retry state. A 401 goes to sign-in. With nothing in either list, the page shows one empty state that links to `/skills/new`.
- The page uses the shared colour tokens and follows the saved theme (`components/theme-script.tsx`).

## Open items

- **Backend:** `GET /projects` returns every user's projects to an admin, and the response has no owner. The page needs it to return only the caller's own projects by default.
- **Backend:** one request per project stays until `GET /projects` can return each project's latest run.
- The result page keeps the chosen platforms only in the tab that created the request. Opened from here in a new tab, it builds the Claude Code package.
- `awaiting_decision` needs the reuse decision page to be connected.

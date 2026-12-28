# FE-16 â€” My skills

**Status:** Searchable, filterable responsive preview page implemented; Registry contract available, authenticated integration pending
**Route:** `/my/skills`

## Frontend work completed

- Added a workspace list for created skills with ready/draft badges, version, platform, and updated date.
- Added local search and status/platform filters, including a recoverable no-results state.
- Added links to create a skill, open a skill, and discover the public library.
- Kept rating disabled until the feedback contract exists.
- Marked all records as preview data; no user-owned data is implied.

## Contract boundary

Backend confirms Registry, Search, Versions, and Ratings contracts are available. Updates and publishing are restricted to the owner or an Admin; takedown is Admin-only. Replace preview records and filters with the authenticated API response, and apply the ownership rules. Feedback-to-analytics event behavior remains pending DE-12 approval.


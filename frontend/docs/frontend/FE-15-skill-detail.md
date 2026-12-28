# FE-15 â€” Skill detail

**Status:** Detail route and tab navigation implemented with clearly labeled preview data; registry/version contracts available, source-field confirmation and integration pending
**Route:** `/library/[skillId]`

## Frontend work completed

- Linked the skill cards in FE-14 to their detail routes.
- Added an Arabic, responsive skill detail view with overview, versions, sources, files, and ratings tabs.
- Added the available preview metadata: category, supported platforms, current version, update date, and source count.
- Added unavailable states for details not present in the current OpenAPI contract. Use, customize, and download actions remain disabled until their APIs are defined.
- Unknown preview IDs return the standard not-found page.

## Contract boundary

Backend confirms Registry, Versions, and Ratings contracts are available. Updates and publishing are restricted to the owner or an Admin; takedown is Admin-only. Replace preview data and apply these permissions when wiring actions. Backend is still reviewing the exact source fields needed by this page; do not infer them from the current source-count fixture.


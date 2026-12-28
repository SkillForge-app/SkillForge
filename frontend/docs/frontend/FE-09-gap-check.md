# FE-09 â€” Gap-check result

**Status:** UI preview implemented; Backend/AI agree on the proposed decision flow. Matching/action API contract is not present in the current Frontend OpenAPI snapshot
**Route:** `/skills/requests/[requestId]/match`

## Frontend work completed

- Added the proposed request-scoped match-result route.
- Added preview states for one match, multiple matches, no match, and lookup error.
- Match cards show a title, summary, platform, version, and descriptive tags without inventing a similarity score.
- Added use, customize, create-new, and retry actions. They explain that service behavior is pending instead of navigating to routes or sending made-up requests.
- Added a state picker so reviewers can inspect all result states while the API is unavailable.

## Contract boundary

Backend and AI have agreed on an `awaiting_decision` state with the choices Use Existing, Customize, and Generate. The current UI preview already represents these choices, but all match data and state changes remain local fixtures. The checked-in OpenAPI contract does not define `awaiting_decision`, the match candidate response, or request/response behavior for these actions; no API call is made by this screen.

Before wiring the flow, add/confirm the OpenAPI status and match-result schemas, plus each action's endpoint/payload and the identifiers returned for continuing with an existing skill, customizing it, or starting a new Design Run. Do not display a similarity score unless the contract supplies one.

FE-09 is complete when the real matching response renders these states and the selected user action starts the agreed flow.


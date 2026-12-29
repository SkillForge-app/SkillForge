# Postmortem: <short title>

<!-- Copy to devops/incidents/YYYY-MM-DD-<short-name>.md. Blameless: describe what the systems and the process
     allowed, not who did what wrong. No secrets, user data, chat ids or raw logs. -->

- **Date of the incident:** YYYY-MM-DD
- **Incident lead:** `<github handle>`
- **Status:** draft | reviewed
- **Severity:** page | no alert (and why it counted as an incident)

## Summary
Two or three sentences: what broke, for whom, for how long, and how it was fixed.

## Impact
- Who was affected (users, the demo room, the team) and how.
- How long: from the first effect to resolved.
- Cost, if any (model spend, lost data).

## Timeline (UTC)
| Time | What happened |
|---|---|
| HH:MM | The first effect (often known only afterwards) |
| HH:MM | Detected: by which alert, or by whom |
| HH:MM | Acknowledged |
| HH:MM | Incident declared |
| HH:MM | Mitigated |
| HH:MM | Resolved |

## Detection
How did we find out? Did the right alert fire, at the right severity, at the right time? If a person noticed
first, why didn't an alert?

## Root cause and contributing factors
- **Root cause:** the change or condition without which it would not have happened.
- **Contributing factors:** what made it worse or longer (a missing alert, an unclear runbook, a manual step).

## What went well

## What went badly

## Where we got lucky

## Action items
| Action | Type (prevent / detect / mitigate) | Owner | Issue |
|---|---|---|---|
| | | `<handle>` | #<number> |

## What we'd alert on
The alert (or runbook change) that would have caught this sooner, if any. Add it with its runbook
([../runbooks/README.md](../runbooks/README.md), "Adding an alert").

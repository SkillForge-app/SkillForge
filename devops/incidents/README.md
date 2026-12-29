# Incidents (OPS-18)

A lightweight process for when something is broken and people are affected. Who is on call and how fast they
answer: [../oncall.md](../oncall.md). What to do for each alert: [../runbooks/README.md](../runbooks/README.md).

## When it's an incident

Declare an incident when any of these happens:
- a `page` alert is still firing 15 minutes after the ack;
- users, or the demo, can't use SkillForge, alert or not;
- a secret leaked ([../runbooks/leaked-secret.md](../runbooks/leaked-secret.md));
- data was lost or damaged.

When in doubt, declare it. Closing an incident that turned out small is cheap; finding out late that it was
big is not.

## The flow

| Step | Who | What |
|---|---|---|
| 1. Detect | Alertmanager, or anyone | A page in the on-call group, or someone notices |
| 2. Acknowledge | The on-call | `ack <alertname>` in the group within 15 minutes (backup after 15) |
| 3. Declare | The on-call | Post `INCIDENT: <one line>` in the group. **The on-call is the incident lead** until they hand it over, in the group |
| 4. Mitigate | The incident lead (+ whoever they ask) | Stop the harm first, find the root cause later: restart, roll back, fake mode, the laptop fallback. Follow the runbook |
| 5. Communicate | The incident lead | Updates in the group at least every hour; the [status issue](../oncall.md#status-issue) for anything outside the group can see |
| 6. Resolve | The incident lead | Users are fine again. Post `RESOLVED: <one line>` in the group, and set the status issue back to `Operational` |
| 7. Postmortem | The incident lead | Within 5 working days, from [postmortem-template.md](postmortem-template.md) |

**Keep a timeline as you go:** times (UTC) and what you saw or did, in the group or in a scratch note. The
postmortem is written from it.

## Postmortems

- **One per declared incident,** blameless: about what in our systems and process let it happen, never about who
  made a mistake.
- **Where:** `devops/incidents/YYYY-MM-DD-<short-name>.md`, by pull request, so the team reviews it. Copy
  [postmortem-template.md](postmortem-template.md).
- **Action items** become GitHub issues with an owner (a GitHub handle) and are linked from the postmortem.
- **Leave out** secrets, user data, chat ids and raw logs. Summarise instead, and link to issues.

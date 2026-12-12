# On-call (OPS-18)

Who answers SkillForge's alerts, how fast, and how they hand over. The runbooks: [runbooks/README.md](runbooks/README.md).
The incident flow: [incidents/README.md](incidents/README.md). How the alerts are made and sent:
[monitoring.md](monitoring.md).

## Who

| Role | GitHub |
|---|---|
| Primary | `zaid2658a-debug` |
| Backup | `engyousefk04-dot` |

**The channel** is the Telegram group **SkillForge On-call**. Alertmanager posts every alert there, and the
on-call people talk there.
- To set up the bot and the group, see [monitoring.md, The on-call channel](monitoring.md#the-on-call-channel-telegram).
- The bot token and the chat id are secrets: Codespaces secrets or shell variables, **never** in this repository.
- People are named here by GitHub handle only. Contact details are kept outside the repository.

## Severities

| Severity | In Telegram | Means | Response |
|---|---|---|---|
| `page` | Loud `[PAGE]`, repeated every hour, then `[RESOLVED]` | Users or the demo are affected now, or soon | Acknowledge, then work it as an incident if it lasts ([incidents/README.md](incidents/README.md)) |
| `ticket` | Silent `[ticket]`, repeated every 12 hours | Something degrades, or a check is blind; nothing is broken for users yet | A GitHub issue (or a comment on an existing one) within 2 working days |
| `test` | Loud `[TEST]` | Nothing is wrong: `monitor.sh test` proving the route | Check that it arrived |

A situation without an alert is handled as a `page` when users or the demo are affected: the demo not coming up,
a leaked secret, the model key's credit gone ([runbooks/README.md](runbooks/README.md), "Without an alert").

## When

There is no 24/7 on-call: SkillForge has no production yet.
- **On-call hours:** demo days (from the rehearsal to the end of the demo), plus any windows agreed at handover.
- **Outside them,** pages are looked at on a best-effort basis, at the latest the next morning. Tickets wait for
  working days.

## Response, during on-call hours

1. **Acknowledge a page within 15 minutes:** reply `ack <alertname>` in the group. Telegram has no
   acknowledge button, so this reply is the record.
2. **No ack after 15 minutes:** the backup takes it, and says so in the group (`ack <alertname> (backup)`).
3. **Within 1 hour:** post a first update in the group (what it is, what you're doing). Use the alert's
   runbook.
4. **Silences:** silence a known alert in Alertmanager (`http://127.0.0.1:9093`, keep the port Private) only
   with an **end time** and a **reason** in the comment. Never silence to make a page stop without working on it.
5. **When users or the demo room can see it,** update the [status issue](#status-issue).

## Escalation

1. The on-call follows the alert's runbook; its "When to escalate" says to whom.
2. By the alert's `team` label:
   - `ai`: the AI lead, for models, prompts, the safety screen and pipeline behaviour;
   - `ops`: DevOps, for the stack, monitoring and the demo;
   - provider accounts, keys and credit: DevOps (OPS-17). Adding credit means spending money, so the key owner
     decides.
3. Code failing in a department's folder goes to that department (Backend, Frontend, Data Engineering), as an
   issue with the log lines. No secrets or user data in it.

The primary is also the AI and DevOps lead today, so for the primary, escalating means bringing in the backup as a
second pair of eyes.

## Handover

Every Monday, and before and after each demo day, the outgoing on-call posts this in the group. The incoming
on-call replies `taken`.

```
Handover <date>, from <handle> to <handle>
- Open incidents: <none | links>
- Active silences: <none | alert, until when, why>
- Tickets firing: <none | alerts, issue links>
- Coming up: <demo days, rehearsals, on-call windows>
- Changes since last time: <deploys, new alerts, config>
- Demo key credit left: <$ from OpenRouter's usage page>
- monitor.sh status: <all targets up | which are down>
```

## Known gaps

- **No dead-man's switch.** If Alertmanager, the bot or Telegram stops delivering, nothing alerts. A quiet group
  doesn't prove that all is well: run `bash devops/monitoring/monitor.sh status` at the start of each on-call
  window, and `monitor.sh test` before each demo day.
- **The monitoring runs only where the stack runs** (a laptop or the demo codespace). When the codespace is
  stopped, nothing is watched.

## Status issue

The pinned GitHub issue **"SkillForge status"** tells people outside the on-call group (the team, the demo room)
whether SkillForge works. The on-call keeps it current. The live view, for the on-call, is the *SkillForge status*
dashboard in Grafana.

- **The title stays `SkillForge status`.** The state is the first sentence of the issue's body,
  `Current state: <state>.`, one of `Operational`, `Degraded` (it works, but slowly, or partly) or `Outage`
  (it doesn't work). Change only that sentence; the rest of the body stays as it is.
- **Update it** when an incident is declared, when the state changes, and when it's resolved: set the body's
  state, and add one comment each time. Never put names, secrets, user data, log dumps or chat ids in it.

  ```
  <UTC time>: <Operational | Degraded | Outage>
  What: <what users see, one line>
  Doing: <what we're doing, one line>
  Next update: <time, or "when resolved">
  ```
- **With the GitHub CLI:**

  ```
  gh issue view <number> --json body --jq .body > body.md       # then edit its first sentence
  gh issue edit <number> --body-file body.md                    # e.g. "Current state: Outage."
  gh issue comment <number> --body-file update.md               # the update above
  ```

  When it's resolved, set `Current state: Operational.` again and add a last comment.

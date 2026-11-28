# The demo doesn't come up on Codespaces

No alert fires for this: you notice it, or someone in the room does. Index: [README.md](README.md). On-call
policy: [../oncall.md](../oncall.md). The demo guide, [docs/devops/demo-codespaces.md](../../docs/devops/demo-codespaces.md),
has every command and the full troubleshooting table; this page is the order to work in, and when to give up on
Codespaces.

## What it means
`bash devops/demo/demo.sh` exits non-zero, a row of its table says `DOWN` or `FAIL`, the codespace won't start or
open, or the Public link doesn't show the app.

## How to check
Work down this list and stop at the first thing that's wrong:
1. **The codespace itself.** Does it open? It may be stopped (idle timeout, or the 12-hour limit), or out of
   quota ("You've used all of your included usage").
2. **Docker.** Right after a start the daemon needs up to a minute: `docker info`.
3. **The table.** `bash devops/demo/demo.sh status` gives one row per service.
4. **The failing row's log.** `bash devops/demo/demo.sh logs <service>`, for example `migrate`, `api`, `worker`
   or `web`.
5. **Match the symptom** in the guide's table: [6. Troubleshooting](../../docs/devops/demo-codespaces.md#6-troubleshooting).
6. **The mode.** The `llm` row says FAKE or LIVE. FAKE although you added the secret means the secrets reach a
   codespace only on start, so restart it.
7. **The Public link.** Is port 3000 still Public? It turns Private again when its protocol changes.
   See [3. Make the frontend port public](../../docs/devops/demo-codespaces.md#3-make-the-frontend-port-public-demo-day-only).

## How to fix
- Use the fix in the guide's table row for your symptom. Then run `bash devops/demo/demo.sh` again; it's
  idempotent.
- **A source commit that doesn't start:** go back to the pinned, rehearsed SHAs
  (`DEMO_BACKEND_REF`, `DEMO_FRONTEND_REF`, [5. Demo day](../../docs/devops/demo-codespaces.md#5-demo-day)).
- **The model key fails or its credit is gone:** run in fake mode, `DEMO_LLM_MODE=fake bash devops/demo/demo.sh`
  ([llm-budget.md](llm-budget.md)).
- **`demo.sh reset` is the last resort.** It deletes the database and the model cache, and the next run
  downloads the model again (minutes).

**On demo day, use this clock**, counted from when you notice the problem:

| Time | Do |
|---|---|
| 0 min | Post `ack demo` in the on-call group. Then go through "How to check" |
| 10 min | Not fixed: switch LIVE to FAKE if the model side is the problem |
| 15 min | Still down: move to the laptop fallback, [7. Fallback](../../docs/devops/demo-codespaces.md#7-fallback-the-same-compose-on-a-laptop) (the same `demo.sh`), and share the screen |
| After | Write it up ([../incidents/README.md](../incidents/README.md)) |

## When to escalate
- 15 minutes without a fix, or any problem in the last hour before the demo: tell the backup in the on-call
  group. The backup prepares the laptop fallback in parallel.
- Backend's or Frontend's code fails to start (a stack trace, not configuration): their department, with the
  log lines. Pin the last good SHA instead of waiting for a fix.
- The demo is down while people are watching: update the status issue (see [../oncall.md](../oncall.md)).

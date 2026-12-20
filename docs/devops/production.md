# The demo/production environment (OPS-16)

**For the project discussion, the AWS staging environment is the production environment.** There is no second
host: what the committee sees, what gets deployed and rolled back, and what the uptime check watches is this one.

| | |
|---|---|
| Web | <https://56-228-58-27.sslip.io> |
| Package downloads | <https://files-56-228-58-27.sslip.io> (presigned links only; `/` answers 404 on purpose) |
| Infrastructure | One EC2 t3.small in eu-north-1, the compose stack run by `devops/deploy/deploy.sh`, all from code: [devops/aws/README.md](../../devops/aws/README.md) (OPS-04) |
| Deploy, roll back, status | **Actions → deploy-staging → Run workflow** from `main` ([below](#one-command-rollback)) |
| Uptime | **Actions → uptime**, every 15 minutes, Telegram on failure ([below](#uptime-check)) |
| Teardown | **15 February 2027** ([below](#teardown)) |

What this means for the rest of the repository:

- The GitHub environment **`staging`** is the one that deploys. The environment `production`, the SSH
  `deploy` workflow (OPS-07, off until the secret `PRODUCTION_SSH_HOST` exists) and the release workflow's
  `production` deploy step (a no-op) stay as they are: there is no other host for them to reach.
- "Production" in the go-live checklist ([devops/go-live.md](../../devops/go-live.md)) means this environment.
  An item done here counts as done on production infrastructure.
- **The LLM runs in fake mode.** Sign-up on the site is open, so real model calls wait for restricted sign-up or
  tunnel mode with Cloudflare Access ([aws/README.md, Real LLM calls](../../devops/aws/README.md#real-llm-calls-on-a-public-staging)).

## Status on 20 December 2026

- The host is up and Caddy serves both names with **Let's Encrypt** certificates (checked from outside: issuer
  Let's Encrypt, valid until 20 March 2027; the files host answers 404 on `/`).
- **No release is deployed yet:** the web host answers **502** (Caddy is up, the web container isn't). The
  first deploy needs `deploy-staging` on `main` and a release tag made after OPS-07 reached `main`
  ([aws/README.md, The first deploy](../../devops/aws/README.md#8-the-first-deploy)). Until then the uptime check,
  once it runs, reports the site as down.

## TLS

Caddy runs on the host and terminates TLS on port 443, the only port open (`ingress_mode = "sslip"`):

- **Certificates:** automatic, over ACME with the TLS-ALPN-01 challenge on 443 (port 80 is never opened). Caddy
  asks **Let's Encrypt** first and falls back to **ZeroSSL** (no key stored: Caddy gets ZeroSSL's EAB credentials
  from an email address, the `ACME_EMAIL` parameter). Renewal is Caddy's, about a month before expiry.
- **Names without a domain:** `sslip.io` resolves `56-228-58-27.sslip.io` to the Elastic IP, so no DNS is
  needed. The cost of that: `sslip.io` is not on the Public Suffix List, so every `*.sslip.io` certificate shares
  Let's Encrypt's limits for that one domain. ZeroSSL is the fallback for exactly that case.
- **Checked from outside** every 15 minutes by the uptime check: curl verifies the chain, the name and the dates,
  so an expired or wrong certificate is an outage.

Details and troubleshooting: [aws/README.md, Ingress](../../devops/aws/README.md#ingress).

## One-command rollback

**Actions → deploy-staging → Run workflow**, branch **`main`**, action **`rollback`**. From a terminal:

```bash
gh workflow run deploy-staging.yml -R SkillForge-app/SkillForge --ref main -f action=rollback
```

It runs `deploy.sh rollback` on the host through the SSM document `skillforge-staging-deploy`: the previous
release starts again from its own checkout and images, **without its migrations** (an older Alembic refuses a
newer schema). The workflow prints `deploy.sh`'s output and fails unless the rollback came up healthy.

- **A deploy that comes up unhealthy rolls itself back** (`deploy.sh` exit 2) to the tag that was running. The
  manual `rollback` is for a release that is healthy but wrong.
- **`status`** as the action shows the current and previous tags.
- **Migrations are not undone.** Releases must be expand/contract ([deploy/README.md, Migrations and
  rollback](../../devops/deploy/README.md#migrations-and-rollback)). When a release breaks that rule, roll back by
  restoring the dump taken before its migrations ([below](#backups-and-restore)).
- **Not rehearsed on this host yet:** it needs two deployed releases. The go-live item "one-command rollback,
  rehearsed on production infrastructure" stays open until it has run here once.

## Backups and restore

What OPS-12 built is for a compose stack ([backup-restore.md](../../devops/runbooks/backup-restore.md)); here
is how it applies on this host.

| | On this host |
|---|---|
| **Before every deploy** | `deploy.sh` takes a `pg_dump -Fc` of the database before the new release's migrations, into `~/skillforge/backups/` of the `skillforge` user. The last 5 are kept. Automatic |
| **A full backup by hand** | OPS-12's `backup.sh`: the database, the roles (`globals.sql`), every bucket and the takedown ledger, each with a fingerprint. In a Session Manager shell: `sudo -iu skillforge`, `cd ~/skillforge/releases/$(cat ~/skillforge/state/current)`, then `bash devops/backup/backup.sh -o ~/skillforge/backups/full`. Use `-o`: a release's folder is deleted once it is neither current nor previous |
| **Restore** | A full backup: OPS-12's `restore.sh`, as in the runbook: into a scratch project first, then `--into-main` only with a backup taken just before. The pre-deploy dumps are single `pg_dump -Fc` files, not backup folders, so `restore.sh` doesn't take them: restore one with `pg_restore` into the stopped stack's database, as the runbook's steps do (drop, `pg_restore --create`, `ANALYZE`). It loses whatever was written after that deploy |
| **The drill** | `drill.sh seeded` makes and checks its own scratch project; on a 2 GiB host, run it while nobody uses the site |

**Where this falls short, and it is accepted for the discussion:**

- **Every backup is on the same disk as the data.** There are no EBS snapshots and no copy off the host. Losing
  the instance or its volume loses staging and its backups. The data is demo data, made again by a deploy and
  the seed.
- **Nothing is scheduled and nothing alerts** on a missing backup (runbook, [Open for
  production](../../devops/runbooks/backup-restore.md#open-for-production), row 8).
- **Not run on this host yet:** `backup.sh`, `restore.sh` and `drill.sh` were checked on local stacks only. On
  the host they work on the compose project `skillforge` that `deploy.sh` runs; the first run here is still to do.

## What is deferred, and why

| Deferred | Why | What is ready |
|---|---|---|
| **A domain** | Cost: a yearly registration, outside the AWS credits, for a demo that lasts about eight weeks. `sslip.io` gives working HTTPS names for free | **Tunnel mode**: `ingress_mode = "tunnel"`, a token and a redeploy; no new instance ([aws/README.md, Switching to tunnel mode](../../devops/aws/README.md#switching-to-tunnel-mode-once-there-is-a-domain)). Never run on a real host |
| **A CDN** | Cost, and no need: a handful of users, one region. CloudFront would also need the domain | Tunnel mode puts Cloudflare's edge in front of the host, free, once there is a domain |
| **Off-host backups, snapshots, high availability, managed databases** | Cost: the $100 of credits pay for one t3.small (about $22 a month); a NAT gateway or managed PostgreSQL would use most of them | OPS-12's scripts; the runbook's [Open for production](../../devops/runbooks/backup-restore.md#open-for-production) table |
| **Prometheus and Alertmanager on the host** (OPS-10) | Memory: the stack nearly fills 2 GiB | The uptime check below covers "is the site reachable" from outside |
| **Real LLM calls** | Open sign-up on a public site would spend real money | Restricted sign-up (Backend), or tunnel mode with Cloudflare Access |
| **Deploy on every merge** (OPS-06) | Deploys are deliberate, with a release tag | `deploy-staging` by hand |

## Uptime check

[`.github/workflows/uptime.yml`](../../.github/workflows/uptime.yml), with
[`devops/uptime/uptime.sh`](../../devops/uptime/uptime.sh). GitHub Actions only, no paid service.

**What it checks**, every 15 minutes and by hand (**Actions → uptime → Run workflow**):

| Check | Passes when |
|---|---|
| `web` | `https://56-228-58-27.sslip.io` answers **200** over valid TLS (at most 3 redirects, HTTPS only) |
| `files` | `https://files-56-228-58-27.sslip.io/` answers **404** over valid TLS: the files host is locked down to presigned downloads |

Each check is tried 3 times, 30 seconds apart, before it counts as failed.

**What it sends**, to the on-call Telegram group ([oncall.md](../../devops/oncall.md)), through OPS-10's bot:

- **One `[PAGE] StagingDown` message** on the first failed run after a good one, with what failed and a link to
  the run;
- **one `[RESOLVED] StagingDown` message** on the first good run after that;
- nothing in between. The previous result comes from GitHub's own run history (the step "Staging is up" of the
  last finished run on the same branch), so nothing is stored anywhere. If a message can't be delivered, the run
  fails before that step, and the next run sends it again.

**Setup, once** (DevOps): the bot's two values as **repository** Actions secrets, with the names they already have
in OPS-10 (not environment secrets: a schedule naming `staging` would record a deployment every 15 minutes).
Without them the check still runs and fails red, but sends nothing.

```bash
gh secret set ONCALL_TELEGRAM_BOT_TOKEN -R SkillForge-app/SkillForge   # prompts; paste the token
gh secret set ONCALL_TELEGRAM_CHAT_ID -R SkillForge-app/SkillForge     # the group's id (monitor.sh chat-id)
```

**On and off:** it runs only while the repository variable `AWS_STAGING_ROLE_ARN` exists, the same switch as
`deploy-staging`; the teardown deletes it. If the address changes (tunnel mode, a new Elastic IP), set the
repository variables `STAGING_WEB_URL` and `STAGING_FILES_URL`.

**Limits:**

- **It runs on schedule only from `main`.** Until this reaches `main`, only manual runs work.
- GitHub starts scheduled runs late when it is busy (often 5 to 15 minutes, sometimes more), and **disables
  schedules after 60 days without activity** in a public repository. An outage can be noticed up to about 30
  minutes late.
- It checks that the site answers, not that a design or compile run works (the API and the workers are behind
  the web app). After a deploy, `deploy.sh`'s health checks cover those.
- While the site is down the run is red every 15 minutes, and GitHub emails the person who last changed the
  schedule about failed runs, depending on their notification settings.

### When the uptime check fails

1. Open the run from the message: its summary says which check failed and how (`HTTP 502`, `curl exit 60`, ...).
2. **`web` answers 502**: the web container is down. **Actions → deploy-staging**, action `status`; if the last
   deploy broke it, action `rollback`.
3. **A TLS error** (`curl exit 60` or `35`): Caddy has no valid certificate. In a Session Manager shell,
   `journalctl -u caddy -n 50` names each issuer's reason.
4. **A timeout or "connection refused"**: the instance may be stopped (EC2 console) or the security group has no
   443 rule. **DNS error**: `sslip.io` itself may be down; nothing to fix on our side.
5. **`files` answers anything but 404**: the Caddyfile changed. `journalctl -u skillforge-ingress -n 20`.

More: [aws/README.md, Troubleshooting](../../devops/aws/README.md#troubleshooting).

## Teardown

**Planned for 15 February 2027.** The discussion is on **21 January 2027**; the weeks after it are a buffer
(a postponed date, questions afterwards). That is about eight weeks from the setup on 20 December 2026, two more
than OPS-04's six. Until the discussion is over, don't tear down, stop the instance, or change the address.

The credits are not the limit: 57 days at about $22 a month is about **$42** of the $100, which last until about
May 2027. The budget emails at $25, $50 and $80 of gross spend: **the $25 email is expected in late January**
and is no surprise; the $50 one before 15 February would mean something other than this design is running.

The steps, in CloudShell: [aws/README.md, Tearing it down](../../devops/aws/README.md#tearing-it-down-after-about-six-weeks).
Deleting the repository variable `AWS_STAGING_ROLE_ARN` at the end turns off both `deploy-staging` and the uptime
check. Then delete the two Telegram repository secrets if nothing else uses them, and update this page.

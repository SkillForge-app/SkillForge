# Staging on AWS (OPS-04)

SkillForge's staging environment: **one EC2 instance in eu-north-1 running the same compose stack and the same
`devops/deploy/deploy.sh` as any Compose host** (OPS-07), for about six weeks on the team's AWS Free plan account
($100 of credits, about 183 days). Created from code only: a one-time bootstrap script for the parts GitHub needs
before Terraform can run, and Terraform for everything else.

**Not applied yet.** Nothing here has run against AWS. Every step below is for a person, in order.

Browsers reach staging one of two ways, chosen by one Terraform variable, `ingress_mode` ([Ingress](#ingress)):

```
 sslip (now: no domain needed)
 browser ── HTTPS :443 ──> Elastic IP ──> Caddy on the host (Let's Encrypt certificates; ZeroSSL as the fallback)
   https://<a-b-c-d>.sslip.io           ──> 127.0.0.1:3000  web (the API through its same-origin /api)
   https://files-<a-b-c-d>.sslip.io     ──> 127.0.0.1:9000  object store: GET/HEAD /skillforge-packages/* only

 tunnel (later, with a domain on Cloudflare): no inbound port at all
 browser ── HTTPS ──> Cloudflare ── tunnel (an OUTBOUND connection from the host) ──> cloudflared on the host
                                                                                       ├─> 127.0.0.1:3000  web
                                                                                       └─> 127.0.0.1:9000  object store (downloads)

 GitHub Actions ── OIDC token ──> AWS STS ──> role skillforge-staging-deploy
 (main, environment staging)                   ├─> push skillforge-* images to ECR
                                               └─> SSM Run Command: ONLY the document skillforge-staging-deploy,
                                                   ONLY on the instance tagged skillforge-deploy=staging
                                                   └─> on the host: the tag's deploy.sh, pulling the images from ECR

 a person ── AWS console / CloudShell ──> SSM Session Manager ──> a shell on the host (no SSH, no key pair)
```

| File | What it is |
|---|---|
| [bootstrap.sh](bootstrap.sh) | Run **once** in CloudShell: the Terraform state bucket, GitHub's OIDC provider, the deploy role. Nothing else |
| [secrets.sh](secrets.sh) | Run in CloudShell: the secrets, as SecureString parameters. Never printed, never in git or in Terraform's state |
| [llm-mode.sh](llm-mode.sh) | Run in CloudShell: switch staging between fake and real LLM calls, with the OpenRouter key and a redeploy ([LLM mode](#llm-mode)) |
| [terraform/](terraform/) | Everything else: network, security group, instance and its role, ECR, settings, the deploy document, the backup bucket, the budget |
| [terraform/staging.tfvars](terraform/staging.tfvars) | Staging's choices that are neither secret nor personal |
| [terraform/files/user-data.sh](terraform/files/user-data.sh) | The instance's first boot: swap, Docker, Caddy, cloudflared, users, the ingress timer |
| [terraform/files/skillforge-ingress.sh](terraform/files/skillforge-ingress.sh) | On the host, every minute: runs Caddy (sslip) or cloudflared (tunnel), as Parameter Store's `MODE` says |
| [terraform/files/deploy-command.sh](terraform/files/deploy-command.sh) | What the deploy document runs on the host |
| [terraform/files/skillforge-aws.py](terraform/files/skillforge-aws.py) | The host's three AWS calls (parameters, ECR password), on Ubuntu's boto3 |
| [terraform/files/skillforge-backup.sh](terraform/files/skillforge-backup.sh) | On the host: the daily backup to S3, the restore's helper ([Backups](#backups)), and the hourly storage purge ([Storage purge](#storage-purge)) |
| [build-images.sh](build-images.sh) | Builds a tag's images the way deploy.sh would, and pushes them to ECR (in the workflow) |
| [../../.github/workflows/deploy-staging.yml](../../.github/workflows/deploy-staging.yml) | Deploy, roll back or check staging, by hand, from main. **Off** until `AWS_STAGING_ROLE_ARN` exists. A tag is deployed only after main's `devops/release/verify_tag.py` trusts it (annotated, on main, signature if signed, created by an org owner; needs the repository secret `RULESET_READ_TOKEN`: [../release.md](../release.md#tag-trust)) |
| [../../.github/workflows/aws.yml](../../.github/workflows/aws.yml) | PR check: terraform fmt, validate and test (security group descriptions, mock provider), shellcheck. No AWS credentials |

## Sizing and cost

### Memory: what the stack really uses

The instance is sized from measured memory, not from the compose limits (the workers' `mem_limit` of 2 GiB and
1 GiB are caps, not reservations).

| Container | Memory | Where it was measured |
|---|---:|---|
| api | 172 MiB | OPS-13 load test, max under load ([perf/README.md](../perf/README.md)) |
| worker | 158 MiB | OPS-13, max under load, **fake** LLM mode |
| compile-worker | 142 MiB | OPS-13, max under load |
| web (Next.js) | 134 MiB | codespace, idle ([demo-codespaces.md](../../docs/devops/demo-codespaces.md)) |
| postgres | 77 MiB | OPS-13, max under load |
| redis | ≤ 45 MiB | OPS-13 |
| objectstore (SeaweedFS) | ~100–200 MiB | **not measured**: an estimate |
| Ubuntu, dockerd, containerd, SSM agent, Caddy or cloudflared | ~350–450 MiB | **not measured**: an estimate |
| **Total** | **≈ 1.2–1.4 GiB** | |

So a **2 GiB** instance holds the running stack with about 0.5 GiB to spare, plus a 2 GiB swap file for peaks.
In **real** LLM mode the api and the worker each also load the embedding model (the api for the registry gap check,
search and publishing; the worker for retrieval): about **+230 MiB per process** (measured locally on 2 Jan 2027,
api RSS 110 -> 338 MiB after the first embedding), so about 0.45 GiB more than the fake-mode figures above, and
nearly all of the spare. That is what the swap file is for. The first boot makes it (`swap_gb`,
[user-data.sh](terraform/files/user-data.sh)), and every deploy and `status` prints the host's memory and swap
(`deploy: memory: ... MiB, swap: ... MiB`), with a warning when there is none.
Two things would not fit, and the design keeps both off the host:

- **Building the images** (Next.js and the Python images) on a 2 GiB host next to the running stack. So the
  `deploy-staging` workflow builds them on a GitHub runner and pushes them to ECR, and the host only pulls
  (deploy.sh's `SKILLFORGE_DEPLOY_REGISTRY`).
- **Monitoring** (Prometheus, Grafana and the rest: ≈ 0.4 GiB measured, [monitoring.md](../monitoring.md)).
  deploy.sh never starts it, and staging doesn't either.

Not measured: the worker in **real** LLM mode, which loads the ONNX embedding model (fastembed; no torch). Staging
starts in fake mode. Before switching to real, watch `free -m` on the host during a design run.

### Which instance

A Free plan account can launch **only the free-tier-eligible types**: t3.micro, t3.small, t4g.micro, t4g.small,
c7i-flex.large and m7i-flex.large. t3.medium needs a paid plan. On-demand Linux prices in eu-north-1 (AWS's
public price list, read 19 Dec 2026), with 730 hours a month:

| Type | vCPU / RAM | $/hour | Instance $/month | + 30 GB gp3 + IPv4 + ECR | $100 lasts |
|---|---|---:|---:|---:|---:|
| **t3.small** (chosen) | 2 / 2 GiB | 0.0216 | 15.77 | **22.23** | **≈ 4.5 months** |
| t3.medium (paid plan only) | 2 / 4 GiB | 0.0432 | 31.54 | 38.00 | ≈ 11 weeks |
| c7i-flex.large | 2 / 4 GiB | 0.09077 | 66.26 | 72.72 | ≈ 6.0 weeks: no margin |
| m7i-flex.large | 2 / 8 GiB | 0.10175 | 74.28 | 80.74 | ≈ 5.4 weeks: too short |

The t4g types are cheaper but arm64, and our images and CI are amd64.

**t3.small** is the only Free plan type that fits the stack and lasts six weeks with room to spare. It runs with
**standard** CPU credits: when its credits run out it slows to its baseline (20% of each vCPU) instead of billing
surplus credits, which t3's default `unlimited` would do. If 2 GiB turns out too small: c7i-flex.large (change
`instance_type`; it is replaced, and the data with it), which only lasts six weeks if it is stopped at night.

### The bill, item by item (t3.small)

| Item | Price in eu-north-1 | Per month | Six weeks (1,008 h) |
|---|---|---:|---:|
| EC2 t3.small, on demand | $0.0216 / hour | $15.77 | $21.77 |
| EBS gp3, 30 GB, encrypted (3,000 IOPS and 125 MB/s are included) | $0.0836 / GB-month | $2.51 | $3.46 |
| Public IPv4: one Elastic IP, attached and in use (kept in both modes) | $0.005 / hour | $3.65 | $5.04 |
| ECR storage, ≤ 3 GB (5 versions × 4 images; estimate) | $0.10 / GB-month | ≤ $0.30 | ≤ $0.41 |
| S3 state bucket (a few KB) | | < $0.01 | < $0.01 |
| S3 backup bucket: at most 28 daily archives ([Backups](#backups)), ≤ 100 MB each (estimate), one PUT a day | $0.023 / GB-month; $0.005 / 1,000 PUTs | ≤ $0.07 | ≤ $0.10 |
| SSM Parameter Store (standard), Session Manager, Run Command | free | $0 | $0 |
| KMS (AWS managed keys aws/ebs, aws/ssm only) | no key fee | $0 | $0 |
| Budgets (one budget, no actions) | free | $0 | $0 |
| Data out to the internet (browsers, or Cloudflare in tunnel mode) | first 100 GB/month free | $0 | $0 |
| sslip.io names, Let's Encrypt and ZeroSSL (ACME) certificates, Caddy; Cloudflare Tunnel (tunnel mode) | free | $0 | $0 |
| ECR to EC2 in the same region | free | $0 | $0 |
| **Total** | | **≈ $22.30** | **≈ $30.79** |

**$100 lasts about 136 days (4.5 months)**, inside the Free plan's 183. Six weeks use about **$31**.

The backup bucket's prices are from AWS's public S3 price list for eu-north-1 (published 14 Dec 2026). The archive size
is a ceiling, not a measurement: an empty stack's archive is 16 KB, and OPS-12's drill dumped 20,000 knowledge chunks
in 43 MB ([backup-restore.md](../runbooks/backup-restore.md#the-restore-drill)). Upload from EC2 to S3 in the same
region and lifecycle expiry are free.

Not included: CPU surplus credits (off, see above), a NAT gateway (there is none: about $35/month would be most of
the credits), EBS snapshots (none are made), a domain (none in sslip mode; tunnel mode needs one, paid yearly outside
AWS), and taxes. The public IPv4 charge is counted in full; the Free plan
may cover part of it, but nothing here relies on that. An Elastic IP costs the same $0.005 an hour as any public IPv4
address while it is attached; **don't stop the instance for long**, because the address is billed attached or not.
The two ingress modes cost the same.

### The budget alarm

[terraform/budget.tf](terraform/budget.tf): one budget of $100 over a **custom period** (from `budget_start` for 210
days, so the thresholds add up across months like the credits do), emailing at **$25, $50 and $80** of actual
spend.

It measures **gross** spend: credits and refunds are filtered out. A budget counts credits by default, and while
the credits cover the bill the net cost is $0, so a default budget would never fire. At about $22 a month, **$25
arrives around week 5**. If $50 arrives within the six weeks, something other than this design is running. Budgets
refresh about three times a day, so an alert can be hours late.

## Security

- **One inbound port in sslip mode, none in tunnel mode.** In `sslip` mode the security group allows **TCP 443
  only**, to Caddy; port 80 is not opened (see [Ingress](#ingress)). In `tunnel` mode it has **no ingress rule**:
  web traffic comes in through the tunnel, which the host opens outward. Outbound is TCP 443 and TCP 80 (Ubuntu's
  mirrors), plus TCP/UDP 7844 in tunnel mode only. Every compose port is published on 127.0.0.1 only, as on any
  deploy.sh host, so the API, Postgres, Redis and the object store's admin and S3 ports are not reachable from
  outside; Caddy forwards only to the web (3000) and, on the files host, only `GET`/`HEAD` under
  `/skillforge-packages/` to the object store (9000).
- **No SSH, no key pair.** A person gets a shell with **SSM Session Manager** (console or CloudShell), recorded
  in CloudTrail.
- **No long-lived AWS key anywhere.** GitHub Actions gets a one-hour session from its OIDC token. The trust names
  the repository by its immutable IDs and requires **environment `staging` AND ref `main`**:
  `repo:SkillForge-app@349914269/SkillForge@1438762792:environment:staging:ref:refs/heads/main`.
- **The deploy role can do almost nothing** ([bootstrap.sh](bootstrap.sh)): push to the `skillforge-*` ECR
  repositories; list instances; run **one** SSM document, `skillforge-staging-deploy`, on instances tagged
  `skillforge-deploy=staging` only; read that command's result. It cannot open a shell, run another command,
  read a parameter, or change any infrastructure. The document takes one value, and SSM checks it against
  `vX.Y.Z | vX.Y.Z-rc.N | rollback | status` before anything runs.
- **The instance role** ([terraform/iam.tf](terraform/iam.tf)): the five SSM agent actions, its own parameters
  (`/skillforge/staging/env`, `/skillforge/staging/ingress`, the tunnel token), pulling its four images, and putting
  new backups under `daily/` in the backup bucket: no read, list or delete there ([Backups](#backups)). **IMDSv2 only, hop limit 1**:
  containers can't reach the metadata service, so nothing in the stack can take the role's credentials.
- **Secrets** are SecureString parameters under `/skillforge/staging/`, created by [secrets.sh](secrets.sh) in
  CloudShell. They are never in git, never in Terraform's state, never printed. The host writes `production.env`
  (mode 600) from them at each deploy. The tunnel token is only ever in cloudflared's environment. The OpenRouter key
  is written into `production.env` only in real LLM mode, and then only the api and the worker get it, as a compose
  secret ([LLM mode](#llm-mode)).
- **Encryption:** the root volume (and, as an account setting, every new EBS volume in the region), the
  parameters, ECR, the state bucket and the backup bucket. All use AWS managed keys, which have no monthly fee.
- **Terraform runs only from CloudShell**, as a person: GitHub has no permission to change infrastructure.

## Ingress

One variable in [terraform/staging.tfvars](terraform/staging.tfvars), `ingress_mode`, picks how browsers reach the
host. Both modes use the same instance, the same Elastic IP and the same cost; switching does not replace the
instance.

| | `sslip` (the default, for now) | `tunnel` (later, once there is a domain) |
|---|---|---|
| Web | `https://<a-b-c-d>.sslip.io` | `https://<tunnel_web_hostname>` |
| Package downloads | `https://files-<a-b-c-d>.sslip.io` | `https://<tunnel_files_hostname>` |
| TLS | Caddy on the host: Let's Encrypt, then ZeroSSL (automatic) | Cloudflare's edge |
| Inbound ports | **TCP 443 only** | **none** |
| Extra outbound | none | TCP/UDP 7844 to Cloudflare |
| Needs | an email address for ZeroSSL (`TF_VAR_acme_email`); no domain | a domain on Cloudflare, a tunnel, its token |
| Private staging? | **no**: public, and anyone can sign up ([real LLM calls](#real-llm-calls-on-a-public-staging)) | yes, with Cloudflare Access |

`<a-b-c-d>` is the Elastic IP with dashes: sslip.io's DNS answers `3-120-45-67.sslip.io` with `3.120.45.67`, so there
is nothing to register. `terraform output web_url files_url` prints both URLs.

- **Port 80 is not opened.** Let's Encrypt checks control of a name with one of three challenges. HTTP-01 needs
  port 80; **TLS-ALPN-01 runs on 443**, the port that is open anyway; DNS-01 needs control of the DNS, which
  sslip.io doesn't give. Caddy tries TLS-ALPN-01 when HTTP-01 is turned off, and the Caddyfile turns it off and
  turns off Caddy's HTTP-to-HTTPS redirect, so Caddy doesn't listen on 80 at all. Typing the site without
  `https://` fails to connect instead of redirecting; share the full URL.
- **Downloads use a subdomain, not a path.** Package links are presigned S3 URLs, path-style
  (`<S3_PUBLIC_ENDPOINT>/skillforge-packages/<key>?X-Amz-Signature=...`). The signature covers the path, so the
  object store must see the path unchanged: a `/files` prefix that Caddy strips would break every link. On
  `files-<a-b-c-d>.sslip.io` Caddy passes only `GET` and `HEAD` under `/skillforge-packages/` to the object store and
  answers 404 to everything else, so its other buckets and its API are not reachable even with a valid key.
  Terraform sets `S3_PUBLIC_ENDPOINT` from the mode, and Backend's `PUBLIC_BASE_URL` (`https://<web host>`, the
  `web_url` output) with it (you set neither).
- **How the host follows the mode.** Terraform writes `MODE`, `WEB_HOST` and `FILES_HOST` under
  `/skillforge/staging/ingress/`. A timer on the host runs
  [skillforge-ingress.sh](terraform/files/skillforge-ingress.sh) every minute: in `sslip` mode it writes the
  Caddyfile (if it changed), stops cloudflared and starts or reloads Caddy; in `tunnel` mode it stops Caddy and
  starts cloudflared. An unknown mode or a malformed host name changes nothing and logs why. Certificates are kept
  in `/var/lib/caddy`, so a reboot or restart doesn't request new ones.
- **Two certificate authorities: Let's Encrypt, then ZeroSSL.** sslip.io is not on the Public Suffix List, so for
  Let's Encrypt every `*.sslip.io` certificate counts against one registered domain, `sslip.io`. Let's Encrypt has
  raised that limit for sslip.io (its README thanks them for it), but the raised limit is shared with every other
  sslip.io user. So Caddy has a second issuer: when Let's Encrypt can't issue a certificate (a rate limit, an
  outage), Caddy tries **ZeroSSL's ACME endpoint**, also with TLS-ALPN-01 on 443, so no extra port.
  - ZeroSSL's ACME needs EAB credentials, but **no key is stored anywhere**: Caddy gets them from ZeroSSL's API with
    an email address (Caddy 2.11.9, `generateZeroSSLEABCredentials`). That email is the one input: export
    `TF_VAR_acme_email` (step 6). Terraform refuses sslip mode without it, and it goes to Parameter Store
    (`/skillforge/staging/ingress/ACME_EMAIL`) and Terraform's state, never to git. Use a team address: it becomes
    a ZeroSSL account. If the parameter is ever missing, the host serves with Let's Encrypt alone and logs a
    warning.
  - Certificates from either are free over ACME. ZeroSSL's own limits are its own (not checked here), separate
    from sslip.io's shared Let's Encrypt limit.
  - If both fail, Caddy keeps retrying with back-off and the site has no certificate until it gets one.
- **Risk: sslip.io itself.** If sslip.io's DNS is down, the names stop resolving. Fine for a team staging site; the
  only fix is a domain of our own, which is what tunnel mode is for.

### Real LLM calls on a public staging

> **Warning.** In sslip mode staging is **public**: anyone who finds the URL can sign up. The Backend has **no
> switch to restrict sign-up** today (`POST /api/auth/register` accepts anyone, checked on the Backend branch on
> 20 Dec 2026), and its spending limits are **per user** (`USER_SKILL_BUDGET_USD`, $0.50 by default), so each new
> account gets a fresh allowance. With real LLM calls, strangers could spend the OpenRouter budget.
>
> So staging runs **fake** (no model calls, no key on the host), and real mode is for **planned sessions only**: the
> discussion and the supervisor's trial, switched on just before and off right after with
> [llm-mode.sh](#llm-mode). Before the first switch, give the OpenRouter key its own **credit limit** in OpenRouter:
> while staging is public, that limit is the only ceiling on what strangers could spend. Real calls for longer than
> a session need one of these first:
>
> - **sign-up restricted** (an invite list or an admin-only sign-up: Backend work that doesn't exist yet), or
> - **tunnel mode with Cloudflare Access** on the web hostname, so only the team's emails reach the site
>   ([Switching to tunnel mode](#switching-to-tunnel-mode-once-there-is-a-domain), and the Access application in
>   [step 5](#5-cloudflare-the-tunnel-tunnel-mode-only), item 4).

### Switching to tunnel mode (once there is a domain)

A variable change and the tunnel token; no new instance.

1. **Cloudflare (clicks)**: the domain on Cloudflare, then the tunnel as in [Cloudflare: the tunnel](#5-cloudflare-the-tunnel-tunnel-mode-only).
2. CloudShell: `bash devops/aws/secrets.sh --set TUNNEL_TOKEN` (hidden prompt).
3. In [terraform/staging.tfvars](terraform/staging.tfvars): `ingress_mode = "tunnel"`, and set
   `tunnel_web_hostname` and `tunnel_files_hostname` to the two public hostnames (the plan refuses tunnel mode
   without them). Commit that.
4. `terraform plan` (with the exports from step 6): it **removes the 443 ingress rule** (80 was never open), adds the
   two 7844 egress rules, and changes `MODE`, `WEB_HOST`, `FILES_HOST`, `S3_PUBLIC_ENDPOINT` and `PUBLIC_BASE_URL`.
   Nothing is
   replaced. `terraform apply` it.
5. Within a minute the host stops Caddy and starts cloudflared (`journalctl -u skillforge-ingress -n 20`). The
   tunnel shows HEALTHY in Cloudflare.
6. **Redeploy the running tag** (Actions → deploy-staging, action = the tag that runs now; `status` shows it), so
   `production.env` gets the new `S3_PUBLIC_ENDPOINT` and `PUBLIC_BASE_URL`. Until then, download links still name
   the sslip.io host,
   which no longer answers.

Back to sslip: the same in reverse (`ingress_mode = "sslip"`, apply, redeploy the running tag). The token can stay in
Parameter Store; cloudflared is stopped.

## LLM mode

Staging runs **fake** (`SKILLFORGE_PIPELINE=fake`, `SKILLFORGE_LLM_BACKEND=fake`: AI's canned pipeline, no model
calls). **real** (`real` + `litellm`) calls models through OpenRouter, paid with the key's credit. One command in
CloudShell switches it, from the repository:

```bash
bash devops/aws/llm-mode.sh            # print the mode, and whether the key is stored
bash devops/aws/llm-mode.sh real       # just before the session
bash devops/aws/llm-mode.sh fake       # right after it
```

**Before the first `real`**, read [Real LLM calls on a public staging](#real-llm-calls-on-a-public-staging). In
OpenRouter, use a key for staging only and set its **credit limit** (Settings → API Keys → the key), for example
the session's budget plus a margin. `real` asks you to confirm that, and changes nothing if you don't type `yes`.
**Real mode is for the discussion and the supervisor's trial only.**

What `real` does, in order:

1. asks you to confirm the key's credit limit;
2. if the key isn't stored yet (or with `--new-key`), runs `secrets.sh --set OPENROUTER_API_KEY`: you paste it at a
   hidden prompt, and it becomes the SecureString parameter `/skillforge/staging/env/OPENROUTER_API_KEY`. It is
   never printed, and never in git or in Terraform's state;
3. sets `SKILLFORGE_PIPELINE` and `SKILLFORGE_LLM_BACKEND`;
4. asks the host which tag runs (the deploy document's `status`), then deploys **that same tag** again with the same
   document the deploy-staging workflow runs, so `production.env` is written again. The images are already in ECR, so
   nothing is built. It takes a few minutes, with deploy.sh's health checks and rollback, as any deploy. If nothing
   is deployed yet, it says so: the first deploy uses the mode;
5. prints the mode.

`fake` does steps 3 to 5 and **changes nothing else**: the key stays in Parameter Store for the next session. To
delete it: `aws ssm delete-parameter --name /skillforge/staging/env/OPENROUTER_API_KEY`.

**Where the key goes.** Only a deploy in real mode writes it into `production.env`: in fake mode the deploy command
leaves it out ([deploy-command.sh](terraform/files/deploy-command.sh)), so the host has no key. In real mode compose
gives it **only to the worker**, as a secret file and not as an environment variable
([compose.yaml](../../compose.yaml), `openrouter_api_key`). The api, the web and the other containers never see it.

- **Terraform doesn't fight the switch.** It creates the two parameters as fake and then ignores their values
  ([ssm.tf](terraform/ssm.tf)), so `terraform apply` never switches staging back. They are no longer in
  `staging.tfvars`' `settings`, and the plan refuses them there.
- **Exit codes:** 0 switched; 1 refused or failed (if it got as far as step 3, Parameter Store says the new mode
  while the host may still run the old one: fix the cause and run it again); 2 or 3: the redeploy was not healthy,
  with deploy.sh's meaning (2: rolled back to the **previous** tag, 3: a person must look).
- **A new key:** switch to fake first, then `llm-mode.sh real --new-key`. The switch recreates the worker. A key
  change alone, in real mode, may not: compose doesn't always recreate a container when only a secret's value
  changed (not checked).
- **Memory:** the worker in real mode loads the ONNX embedding model, which was never measured on this host
  ([Sizing](#memory-what-the-stack-really-uses)). Watch `free -m` during the first real session.
- **A deploy refused with "another deploy is running"** during a switch: the daily backup holds the deploy lock
  for a minute or two around 03:15 UTC ([Backups](#backups)). Run the switch again.

## Setting it up, step by step

You need: the AWS account's root sign-in and admin rights on the GitHub repository. In `sslip` mode (the default)
that's all: no domain, no Cloudflare. Tunnel mode also needs a Cloudflare account with a domain on it (step 5).

> **Don't** join this account to an AWS Organization or set up Control Tower: either one upgrades a Free plan
> account and **ends its credits at once**.

### 1. Console: lock the root user (clicks)

1. Sign in as root. **IAM → Security credentials** (top right, your name): **Assign MFA device**.
2. Check there is **no access key** for root. There should be none.

### 2. Console: an admin user for yourself (clicks)

1. **IAM → Users → Create user**: for example `staging-admin`, **Provide user access to the AWS Management Console**,
   with a password you choose.
2. **Attach policies directly → AdministratorAccess**. Create.
3. Sign in as that user, then **Security credentials → Assign MFA device**. **Do not create access keys.**

Use this user from now on; `bootstrap.sh` refuses the root user.

### 3. CloudShell: the bootstrap (once)

Top right of the console, set the region to **Europe (Stockholm) eu-north-1**, then open **CloudShell** (the `>_`
icon). Then:

```bash
git clone https://github.com/SkillForge-app/SkillForge.git ~/SkillForge   # after this PR is merged into main
cd ~/SkillForge
bash devops/aws/bootstrap.sh
```

It prints the state bucket (`skillforge-tfstate-<account id>`) and the role ARN
(`arn:aws:iam::<account id>:role/skillforge-staging-deploy`). `bash devops/aws/bootstrap.sh --check` shows what
exists without changing anything.

### 4. GitHub settings

From any machine with `gh`, signed in as a repository admin:

```bash
# (a) The OIDC subject also says the ref, so AWS can require main AND staging. Repository-wide; no other workflow
#     uses OIDC today. Then check: the prefix stays repo:SkillForge-app@349914269/SkillForge@1438762792
gh api -X PUT repos/SkillForge-app/SkillForge/actions/oidc/customization/sub \
  -F use_default=false -F use_immutable_subject=true \
  -f 'include_claim_keys[]=repo' -f 'include_claim_keys[]=context' -f 'include_claim_keys[]=ref'
gh api repos/SkillForge-app/SkillForge/actions/oidc/customization/sub

# (b) Only main may deploy to the staging environment (GitHub's side of the same rule).
gh api -X PUT repos/SkillForge-app/SkillForge/environments/staging --input - << 'EOF'
{"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
EOF
gh api -X POST repos/SkillForge-app/SkillForge/environments/staging/deployment-branch-policies -f name=main -f type=branch

# (c) The workflow's on/off switch: the role ARN from step 3 (an address, not a secret).
gh variable set AWS_STAGING_ROLE_ARN --repo SkillForge-app/SkillForge --body 'arn:aws:iam::<account id>:role/skillforge-staging-deploy'
```

The same settings in the web UI: (a) has no UI (API only); (b) is **Settings → Environments → staging →
Deployment branches and tags → Selected branches and tags → main**; (c) is **Settings → Secrets and variables →
Actions → Variables → New repository variable**.

### 5. Cloudflare: the tunnel (tunnel mode only)

**In `sslip` mode, skip this step**, and skip `--set TUNNEL_TOKEN` in step 6.

1. **Zero Trust → Networks → Tunnels → Create a tunnel → Cloudflared**, name `skillforge-staging`.
2. On the install page, **copy only the token** (the long string after `--token`). Don't run the install command:
   the host installs cloudflared itself.
3. **Public hostnames → Add a public hostname**, twice:

   | Hostname (example) | Service |
   |---|---|
   | `staging.<your domain>` | `HTTP` `localhost:3000` |
   | `files-staging.<your domain>` | `HTTP` `localhost:9000` |

4. Recommended, and **required before real LLM calls** ([why](#real-llm-calls-on-a-public-staging)):
   **Zero Trust → Access → Applications**, a self-hosted application on `staging.<your domain>` that allows only the
   team's emails, so staging isn't open to the internet. Leave
   `files-staging` without Access: package downloads are presigned URLs.

### 6. CloudShell: secrets, then Terraform

```bash
cd ~/SkillForge
bash devops/aws/secrets.sh                      # the 9 generated secrets (existing ones are kept)
bash devops/aws/secrets.sh --set TUNNEL_TOKEN   # tunnel mode only: paste the token from step 5 (hidden)
bash devops/aws/secrets.sh --list               # names and dates only

# Terraform 1.17.3, checked against HashiCorp's signed checksums (uname -m: x86_64 or aarch64).
case "$(uname -m)" in
  x86_64)  arch=amd64; sum=c020da3e2b9e6ab1484119034bfe4233aa2b1669fc10e2455edded020ccd0510 ;;
  aarch64) arch=arm64; sum=f776c79bfd8ab9c2ddef36a2a2c27b8b44f9cd0ab56f7e6ce1e39e5884a985db ;;
esac
curl -fsSLo /tmp/tf.zip "https://releases.hashicorp.com/terraform/1.17.3/terraform_1.17.3_linux_${arch}.zip"
echo "${sum}  /tmp/tf.zip" | sha256sum -c - && mkdir -p ~/bin && unzip -o -q /tmp/tf.zip terraform -d ~/bin

# The AWS provider is ~800 MB unpacked and CloudShell's home keeps only 1 GB: Terraform's data goes in /tmp
# (gone when the session ends; `terraform init` again next time).
export TF_DATA_DIR=/tmp/skillforge-tf
export TF_VAR_account_id="$(aws sts get-caller-identity --query Account --output text)"
export TF_VAR_budget_emails='["you@example.org"]'      # who gets the budget alerts (not committed)
export TF_VAR_acme_email='team@example.org'             # sslip mode: the ZeroSSL fallback's account (not committed)
cd devops/aws/terraform
# staging.tfvars says ingress_mode = "sslip". Tunnel mode: see "Switching to tunnel mode" first.
terraform init -backend-config="bucket=skillforge-tfstate-${TF_VAR_account_id}"
terraform plan -var-file=staging.tfvars -out=/tmp/skillforge.tfplan
terraform apply /tmp/skillforge.tfplan
terraform output web_url files_url     # the site's two URLs
```

Read the plan before applying: 51 resources in either mode, all named `skillforge-staging*` or
`skillforge-*`, plus the account setting "EBS encryption by default". The security group has one ingress rule,
TCP 443 from anywhere, in sslip mode, and none in tunnel mode. Seven of the 51 are the backup bucket and its
settings ([Backups](#backups)); one is the kb-ingest document ([Knowledge-base ingest](#knowledge-base-ingest)).

### 7. Check the host

The first boot takes a few minutes. Then:

```bash
aws ssm start-session --target "$(terraform output -raw instance_id)"
# on the host:
sudo tail -n 20 /var/log/skillforge-user-data.log    # ends with "done"
systemctl list-timers skillforge-ingress            # runs every minute
journalctl -u skillforge-ingress -n 20              # once: "caddy.service started (mode sslip)" (or "... (mode tunnel)")
systemctl status caddy                              # sslip: active (running)
systemctl status skillforge-cloudflared             # tunnel: active (running), HEALTHY in Cloudflare
free -m
```

In sslip mode, `https://<a-b-c-d>.sslip.io` should already answer with a valid certificate (a 502 before the first
deploy: Caddy is up, the web container isn't yet). The certificate takes up to a minute after Caddy starts;
`journalctl -u caddy -n 50` shows it being obtained.

### 8. The first deploy

1. This PR has to reach **main**: the workflow must be on main, and AWS trusts only main.
2. A **release tag** made after OPS-07 reached main (deploy.sh refuses older tags; `v0.1.0-rc.1` is older). See
   [release.md](../release.md).
3. **Actions → deploy-staging → Run workflow**, branch **main**, action = the tag. It builds and pushes the images,
   then runs the deploy on the host. The run's log (public, like the repository) shows only the exit code, the
   release tag and its commit, what runs now, and the SSM command id: deploy.sh's own output, which can hold the
   containers' last log lines, stays in AWS (Systems Manager → Run Command → Command history → the command id →
   Output) and on the host (`~skillforge/skillforge/logs/`).
4. Once, after the first deploy (deploy.sh's README, "Host setup", step 5), in a Session Manager shell. The password
   is the `AI_READER_PASSWORD` parameter: open it in the console (Systems Manager → Parameter Store → Show
   decrypted value) and type it at the prompt:

   ```bash
   sudo -iu skillforge
   docker exec -it skillforge-postgres-1 psql -U skillforge -d skillforge -c '\password skillforge_ai_reader'
   ```
5. Check it through the API: run the API checks in the release's smoke checklist (for v0.1.0-rc.2:
   [docs/devops/staging-release-v0.1.0-rc.2.md](../../docs/devops/staging-release-v0.1.0-rc.2.md), "The product,
   through the API"). On the host, run `smoke.sh` and `integration-check.sh`: 401 without a login, 404 for another
   account's project, a design and a compile run, and **the package download** with its sha256. That download is
   the check that `S3_PUBLIC_ENDPOINT` and the files host work (through Caddy, or through the tunnel). The browser
   check (sign up, design, compile and download in the web app) comes in rc.3, after the Frontend wiring
   (FE-05/06/07/08/10). The pinned Frontend `4259274` doesn't call the API from those pages yet.

## Running it

| To | Do |
|---|---|
| Deploy a tag | **Actions → deploy-staging → Run workflow** (from main), action = `vX.Y.Z` |
| Roll back | the same, action = `rollback` (deploy.sh rollback: the previous tag, without its migrations) |
| See what runs | the same, action = `status` |
| Get a shell | `aws ssm start-session --target <instance id>` (CloudShell), or **EC2 → the instance → Connect → Session Manager**; then `sudo -iu skillforge` |
| Change a setting | edit `settings` in staging.tfvars, `terraform apply`, then deploy (production.env is written at each deploy) |
| Switch the LLM mode | `bash devops/aws/llm-mode.sh real` before a planned session, `... fake` right after ([LLM mode](#llm-mode)). That money is OpenRouter's, not AWS's |
| Back up now | `sudo systemctl start skillforge-backup` in a session, then `journalctl -u skillforge-backup -n 30` ([Backups](#backups)) |
| Retry queued file deletes now | `sudo systemctl start skillforge-storage-purge` in a session, then `journalctl -u skillforge-storage-purge -n 20` ([Storage purge](#storage-purge)) |
| Restore from a backup | [staging-restore.md](../runbooks/staging-restore.md) |
| Save credits | **EC2 → Stop instance** when nobody uses staging (compute stops; the volume and the Elastic IP are still billed, about $6/month). Start it again before a deploy; the address and the URLs stay the same |
| Change the ingress mode | [Switching to tunnel mode](#switching-to-tunnel-mode-once-there-is-a-domain) |
| Load the knowledge base | **Actions → kb-ingest → Run workflow** (from main): a dry run first, then `apply` ([Knowledge-base ingest](#knowledge-base-ingest)) |

### Rotating a secret

`bash devops/aws/secrets.sh --set NAME`, then deploy. The exceptions are `POSTGRES_PASSWORD` and
`AI_READER_PASSWORD`, because PostgreSQL keeps them in its volume: change them in the database first (`\password`,
as in step 8), then in Parameter Store, then deploy. `TUNNEL_TOKEN` (tunnel mode): after changing it, restart the
service in a session (`sudo systemctl restart skillforge-cloudflared`). `OPENROUTER_API_KEY`: see
[LLM mode](#llm-mode), "A new key". `CRAWLER_DB_PASSWORD`: `--set` it, run deploy-staging `status` (it writes production.env), then kb-ingest
`crawler-role` with `apply`, which sets the new password on the role.

## Knowledge-base ingest

**Actions → kb-ingest → Run workflow** (from main; the `staging` environment's reviewers approve each run) loads the
knowledge base the worker's retrieval reads (`knowledge.knowledge_chunks`) with Data Engineering's ingest, on the
host, without exposing the database or handing a `DATABASE_URL` to anyone. Each run is a **dry run unless `apply`
is ticked**. There are two commands, and nothing else can be run:

| command | What it runs on the host | Dry run | apply |
|---|---|---|---|
| `crawler-role` | the release's `devops/scraping/init/db-init.sh` as the database owner: `skillforge_crawler` with DE's knowledge tables only, its password from `CRAWLER_DB_PASSWORD` | says whether the role exists and whether it can log in | creates or refreshes the role and its grants |
| `kb-sources` | `python -m skillforge_data.seed_knowledge --remove [--apply]`, then `python -m skillforge_data.ingest --manifest data/seed/kb-sources.tsv --pipeline-version kb-2027-01 --limit N`, as `skillforge_crawler` | reads the manifest, the deny list and `active_config`, and runs the seed's own dry run (rolled back): nothing is fetched or written | removes the starter seed, runs the ingest, and loads the seed again only if nothing is visible afterwards |

**Why the starter seed is removed first.** `knowledge.active_config` holds one chunk config, and the chunk config
includes the pipeline version: the seed's (`ai-fixture-passages-1`, #230) is not the ingest's (`kb-2027-01`), so
with the seed in place the ingest refuses (exit 2), and crawled rows would never be shown. The embedding model,
`embedding_version` and AI's extract fingerprint are the same for both (AI's retrieval config). The seed's
`--remove` deletes only the fixture's own sources, and the run refuses first if any manifest URL is a seed page, so
a crawled row is never deleted; the run also fails (exit 5) if there are fewer crawled sources afterwards. Once
crawled rows are visible, deploy.sh's `--if-empty` seed does nothing. If an apply leaves nothing visible at all
(every page failed, say), the starter set is loaded again (`reseeded=1`).

**Where it runs.** The SSM document `skillforge-staging-kb-ingest` ([terraform/ssm.tf](terraform/ssm.tf),
[files/kb-ingest-command.sh](terraform/files/kb-ingest-command.sh), [files/kb-ingest-steps.py](terraform/files/kb-ingest-steps.py)):

- as `skillforge`, under deploy.sh's own lock, so a deploy and an ingest never overlap;
- only when the running release has `data/skillforge_data/ingest.py`, `seed_knowledge.py` and `data/seed/kb-sources.tsv`
  (kb-sources), and the host has at least 400 MiB available and 1200 MiB with the free swap;
- in ONE one-off container of the image the running worker uses (AI's code), with the `models` volume and the
  release's `data/` read-only, as uid 10001, read-only root, no capabilities, **1 GiB and no swap, 1 CPU at the lowest
  weight, the highest OOM score** (the kernel kills it, not the site), stopped after 45 minutes;
- on a network made for the run, with only postgres on it (alias `postgres`), removed at the end: the crawl reaches
  the internet and the database, but not the api, redis, the object store or the web app. `crawler-role`'s network
  is internal;
- with the deny list from the volume `skillforge_scraping-deny-list` (remove-url's, `compose.scraping.yaml`),
  read-only, as `SKILLFORGE_DENY_LIST=/var/lib/skillforge/deny/deny-list.txt`. **If the volume does not exist yet it
  is created empty** (an empty list means "nothing removed"), with compose's labels, and the run prints
  `deny_list_volume=created_empty`; a volume without its `deny-list.txt` is refused;
- with `DATABASE_URL` built on the host from `production.env`'s `CRAWLER_DB_PASSWORD`, in a mode-600 env file: never
  printed, never on a command line.

**What the log shows.** The workflow's log and summary get only `key=value` lines for listed keys: counts (manifest
`urls`, `domains`, `deny_listed`; the `seed_chunks`, `crawl_sources`, `crawl_chunks` and `visible_chunks` before and
after; DE's `pages_*`, `documents`, `chunks`, `embeddings`), timings (`seconds_*`) and fixed words (`status`,
`active_config`). Skipped = `pages_unchanged + pages_duplicate + pages_rejected`; denied = `deny_listed`
(`pages_blocked` counts robots.txt and the deny list together). Page text, URLs, errors and the containers' logs stay
in the SSM command's output in AWS and in `~skillforge/skillforge/logs/kb-ingest-<time>.log` (mode 600).

**Exit codes** (the workflow says which): 0 done (a dry run passed, or the ingest ended `succeeded` or `partial`);
1 a step failed; 2 `active_config` is another config, nothing removed or fetched; 3 refused before anything changed
(the release, the lock, memory, the password or role, the deny list, a seed page in the manifest); 4 stopped after
45 minutes (rows written before that stay); 5 fewer crawled sources than before (must never happen: look first).

**Once, before the first run** (CloudShell, as in step 6; the PR that added this has the exact commands):
`bash devops/aws/secrets.sh` (makes `CRAWLER_DB_PASSWORD`), `bash devops/aws/bootstrap.sh` (the role may send the
new document), `terraform apply` (creates it), deploy-staging `status` (writes `production.env` with the password),
then kb-ingest `crawler-role` dry run and `apply`. Then `kb-sources`: a dry run, `apply` with limit 5, read the
counts, then a bigger limit.

## Backups

Once a day the host backs up the running stack with OPS-12's own scripts and puts the archive in S3, off the host.
The restore: [staging-restore.md](../runbooks/staging-restore.md).

| | |
|---|---|
| When | 03:15 UTC (plus up to 10 minutes), the systemd timer `skillforge-backup.timer`. If the instance was stopped at that time, the backup runs soon after it starts (`Persistent`) |
| What | the running release's own [devops/backup/backup.sh](../backup/backup.sh) (OPS-12): `pg_dump` of the database, the roles, every bucket, the deny-list volume if there is one, fingerprints, `SHA256SUMS` ([what is in a backup](../runbooks/backup-restore.md#what-is-in-a-backup)). Not Redis, not the models volume |
| Where | `s3://skillforge-staging-backups-<account id>/daily/staging-<UTC time>-<tag>.tar.gz` (`terraform output backup_bucket`), with the archive's sha256 and the tag in the object's metadata. The last 2 archives are also kept on the host, in `~skillforge/skillforge/daily-backups/` |
| How long | 14 days (`backup_retention_days`). A version that is replaced or expires is kept 14 more days, so at most 28 archives are stored |
| The bucket | [terraform/backup.tf](terraform/backup.tf): private (public access blocked, ACLs off), SSE-S3, versioned, TLS only. `terraform destroy` refuses to delete it while it holds backups |
| Who can do what | The host: **PUT under `daily/` only**. No read, list or delete, so a host that someone takes over can't read the backups or erase them, and writing over one keeps the old version. People: from CloudShell |
| Cost | ≤ $0.07 a month ([the bill](#the-bill-item-by-item-t3small)) |

**How it gets onto the host.** `user_data` runs on the first boot only, so the deploy document installs
`/usr/local/sbin/skillforge-backup` ([terraform/files/skillforge-backup.sh](terraform/files/skillforge-backup.sh)) and
writes its timer on **every run**: a deploy, a rollback or `status`. Before the first deploy there is nothing to back
up. After `terraform apply`, the next run of the document (the first deploy, or `llm-mode.sh`) installs the timer.

**A backup and a deploy never overlap.** The backup holds deploy.sh's own lock while backup.sh runs (seconds to a
couple of minutes at staging's size), and waits up to 45 minutes for a deploy that is running. A deploy that starts
during a backup is refused with "another deploy is running" before it changes anything: run it again.

**How it runs.** OPS-12's scripts expect a repository root with a `.env`. The host has the release's checkout
(`releases/<tag>/`) and `production.env`, so the backup runs them from a throwaway folder of symbolic links to the
checkout, whose `.env` is a link to `production.env`. Nothing is written into the release, and there is no second
copy of the secrets. It runs as the `skillforge` user, and the archive is mode 600.

**Check it without a shell:** Actions → deploy-staging, action = `status`. After deploy.sh's status, the output has
the backup's `backup:` lines, read on the host by `skillforge-backup status`:

```text
backup: timer enabled, next run Mon 2026-12-21 03:22:38 UTC
backup: last run 2026-12-20 03:19:02 UTC (13 h ago): ok
backup: last upload s3://skillforge-staging-backups-<account id>/daily/staging-20261220T031902Z-v0.1.0-rc.2.tar.gz 13 h ago
backup: newest archive on the host: daily/staging-20261220T031902Z-v0.1.0-rc.2.tar.gz (16K, 13 h ago)
```

A failed run shows `FAILED (exit-code, exit 1)` and a `backup: last error ...` line with the reason, and when the last
upload is more than 26 hours old (or there is none) there is a `backup: WARNING: no upload in the last 26 hours` line.
The last run comes from systemd and is forgotten when the instance stops and starts; the last upload and the last
error come from the journal, which is kept across restarts. "Last upload" is the host's own record of a successful
PUT. It can't list the bucket (its role may only put), so for the bucket's own view use CloudShell:
`aws s3 ls s3://skillforge-staging-backups-<account id>/daily/`.

In a session:

```bash
sudo skillforge-backup status                  # the same lines (root, to read the journal)
journalctl -u skillforge-backup -n 30          # the last run ends with "put s3://..."
sudo systemctl start skillforge-backup         # one now, for example before a risky change
```

> **No alert.** A failed backup is visible in `status` and the journal, but nobody is told. Run `status` before you
> rely on a backup. OPS-12's "scheduled backups and alerts" is still open
> ([backup-restore.md](../runbooks/backup-restore.md#open-for-production)).

### Storage purge

When someone deletes a project or an account (Backend P2-6), the API deletes the rows at once and removes the
project's files right after: the compilation packages in the packages bucket and the artifact folders. A file it
could not remove (the object store was down, say) stays queued in the database table `storage_deletions`, and is
retried later with a growing wait (2, 4, 8 ... minutes, at most a day).

| | |
|---|---|
| When | every hour (plus up to 5 minutes), the systemd timer `skillforge-storage-purge.timer`, `Persistent` like the backup |
| What | `skillforge-backup purge`: Backend's `python -m backend.app.services.storage_purge` in the running `api` container. Exit 0: every due file removed; 1: some failed and stay queued (the unit then shows failed) |
| Skipped | while deploy.sh's lock is held (a deploy or a backup is running): the purge never takes that lock, so it can't make a deploy refuse. Also when the running release's Backend predates P2-6 (no purge module): nothing to do, exit 0 |
| Installed | by `skillforge-backup install`, in the same deploy document run as the backup timer. No AWS resource, permission or cost of its own: it runs in the api container with the credentials the api already has |

`status` (Actions → deploy-staging, action = `status`) ends with the purge's lines:

```text
purge: timer enabled, next run Mon 2027-01-04 11:03:12 UTC
purge: last run 2027-01-04 10:02:40 UTC (31 min ago): ok
```

In a session:

```bash
sudo systemctl start skillforge-storage-purge    # one now
journalctl -u skillforge-storage-purge -n 20     # "Storage purge completed: removed=N failed=M"
```

### Tearing it down (after about six weeks)

In CloudShell, with the exports from step 6:

```bash
cd ~/SkillForge/devops/aws/terraform
terraform init -backend-config="bucket=skillforge-tfstate-${TF_VAR_account_id}"
# First empty the backup bucket in the console (S3 → skillforge-staging-backups-<account id> → Empty): destroy
# refuses a bucket that still holds backups. Keep a copy of the last backup first if anyone might want the data.
terraform destroy -var-file=staging.tfvars        # instance, volume and its data, ECR images, everything Terraform made
aws ssm delete-parameters --names $(aws ssm get-parameters-by-path --path /skillforge/staging --recursive --query 'Parameters[].Name' --output text)
aws iam delete-role-policy --role-name skillforge-staging-deploy --policy-name staging-deploy
aws iam delete-role --role-name skillforge-staging-deploy
aws iam delete-open-id-connect-provider --open-id-connect-provider-arn "arn:aws:iam::${TF_VAR_account_id}:oidc-provider/token.actions.githubusercontent.com"
# The state bucket last; it is versioned, so empty it in the console (S3 → the bucket → Empty), then delete it.
```

Then delete the repository variable `AWS_STAGING_ROLE_ARN`, which turns the workflow off, and the Cloudflare tunnel
if there is one. `terraform destroy` releases the Elastic IP, so the sslip.io names stop pointing at us.

## Troubleshooting

- **"Not authorized to perform sts:AssumeRoleWithWebIdentity".** The workflow prints the subject GitHub sent.
  If it differs from the trusted one (`bash devops/aws/bootstrap.sh --check`): first check step 4 (a). The exact
  form of a customized immutable subject is GitHub's, and not every part of it is in GitHub's docs. If the printed
  subject names this repository, `environment:staging` and `ref:refs/heads/main`, run again:
  `GITHUB_OIDC_SUB='<the printed subject>' bash devops/aws/bootstrap.sh`.
- **The instance is not in Session Manager** (Fleet Manager shows nothing after 10 minutes): the host role has only
  the five SSM agent actions AWS documents. Set `attach_ssm_managed_core = true` (AWS's
  AmazonSSMManagedInstanceCore), apply, and reboot the instance from the console.
- **The site doesn't load:** first `journalctl -u skillforge-ingress -n 20` on the host: it says which mode it
  applied, or why it changed nothing.
  - *sslip mode*: `systemctl status caddy`, `journalctl -u caddy -n 50`. "Connection refused" or a timeout: the URL
    lacks `https://` (port 80 is closed on purpose), or the security group has no 443 rule (check
    `ingress_mode`). A certificate error: Caddy couldn't get one yet, from Let's Encrypt or from ZeroSSL; its log
    names each issuer's reason (wait: Caddy retries). "your email address is required to use ZeroSSL's ACME
    endpoint" or "failed getting EAB credentials": check the `ACME_EMAIL` parameter. The name doesn't resolve:
    `dig +short <a-b-c-d>.sslip.io`; if sslip.io is down, the site is down until it's back. A 502: the web
    container isn't running (`status` action).
  - *tunnel mode*: the tunnel's status in Cloudflare; `systemctl status skillforge-cloudflared` and
    `journalctl -u skillforge-cloudflared -n 50`. Until `TUNNEL_TOKEN` exists, the service retries every 30 s.
- **Downloads fail after a mode switch:** the running tag wasn't redeployed, so `S3_PUBLIC_ENDPOINT` names the old
  host. Redeploy it.
- **A deploy refused (exit 1)**: its output names the missing setting or secret, the tag, or the image. A missing
  ECR repository means a new image name: add it to `images` in [terraform/locals.tf](terraform/locals.tf) (and it
  must start with `skillforge-`).
- **Memory:** `free -m` and `docker stats --no-stream` in a session. Swapping all the time means 2 GiB is too small:
  see "Which instance". The `status` action prints `deploy: memory: <n> MiB, swap: <n> MiB`; a deploy or `status` that
  says `WARNING: no swap` means the first boot's swap file is missing. Make it by hand in a session, as root (the
  same steps as user-data.sh, safe to run twice; no new AWS resource, no cost):
  `swapon --show=NAME --noheadings | grep -qx /swapfile || { fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile; }`,
  then `grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab`, then
  `printf 'vm.swappiness=10\n' > /etc/sysctl.d/90-skillforge.conf && sysctl -p /etc/sysctl.d/90-skillforge.conf`.

## What this does not do, and what is not verified

- **Nothing has run against AWS.** `terraform validate` passes and the scripts pass shellcheck; nothing has been
  planned against a real account (a plan needs credentials).
- **Never run:** the bootstrap, the trust with the customized subject, the deploy document, the first boot on a
  real instance, the Elastic IP on its network interface, Caddy getting a certificate for an sslip.io name from
  Let's Encrypt or from ZeroSSL (including the EAB request and the fallback itself), a mode switch on a real host, the tunnel, ECR pulls on the host, the budget with its filter.
- **Tested in a container only:** the first boot script (Ubuntu 24.04, with stand-ins for systemd and the AWS
  calls) installs Caddy from its checked .deb; the ingress script writes a Caddyfile that `caddy validate`
  accepts (`caddy adapt`: ACME with the HTTP challenge off, a listener on :443 only), does nothing when nothing
  changed, switches sslip → tunnel, and refuses an unknown mode and a malformed host name. Tunnel → sslip was not
  run. With Caddy 2.11.9's `caddy adapt`, the issuers are Let's Encrypt (the default CA) then ZeroSSL's
  `https://acme.zerossl.com/v2/DV90` with the email, both with the HTTP challenge off; without `ACME_EMAIL` only
  Let's Encrypt, with a warning; a malformed email is refused and the Caddyfile stays as it was.
- **Estimates, not measurements:** SeaweedFS's and the OS's memory, and the worker's in real mode; ECR's stored
  size (a version's four images are 3.5 GB unpacked: api and worker 1.45 GB each, web 387 MB, s3tools 251 MB,
  built locally with `build-images.sh --no-push` on 20 Dec 2026; ECR keeps compressed layers, shared between
  versions).
- **`build-images.sh` was run locally** (`--no-push`, a scratch clone tagged `v0.0.0-rc.1`, never pushed): it built
  the four images this README names. Its push path and the workflow have not run.
- **One instance, no high availability:** losing it loses staging's data since the last daily backup
  ([Backups](#backups)). deploy.sh's `pg_dump` before each migration is on the same disk. Fine for six weeks of
  staging; not a production design.
- **LLM mode and backups (OPS-staging-ops):** neither has run against AWS. Tested without AWS:
  - `llm-mode.sh` with a stand-in for the aws CLI: the confirmation, the key through `secrets.sh` at a hidden prompt
    (never printed, never on a command line), both parameters with Terraform's description, `status` then the
    running tag, the key left in place by `fake`, nothing deployed yet, a rollback (exit 2), a refused
    `send-command` (fails at once);
  - the deploy command's key filter: no key line unless `SKILLFORGE_PIPELINE=real`;
  - `skillforge-backup` in Ubuntu 24.04 with its own boto3 (1.34.46) against a real postgres and SeaweedFS stack
    (in its own Docker daemon) and a stand-in S3 (moto): OPS-12's unchanged backup.sh through the throwaway root,
    one PUT with SSE and the sha256 in the metadata, `SHA256SUMS` inside the archive, no secret in the archive, a
    stale lock removed, a live one waited for, 2 archives kept locally, root refused, `restore --check` up to the API
    image, archives with links or members outside their folder refused;
  - `skillforge-backup install` and `status` under real systemd 255 (Ubuntu 24.04, in a container): the units pass
    `systemd-analyze verify`, the timer is enabled and scheduled, and `status` reports no timer, never run, a failed
    run with its error line, a successful upload with the newest local archive, and a failure after a success;
  - Terraform: `terraform test` with a mock provider (the bucket's settings, the host's PUT-only grant, the mode
    parameters, the document's scripts byte for byte), and the two `moved` blocks against a state made by the
    previous configuration.
  - **Not run:** a real backup started by the timer on the host, the upload with the instance role, the bucket policy and lifecycle on
    AWS, a real switch and redeploy, and any `restore` past `--check` (as OPS-12's `--into-main`).
- **Only GitHub's side of "main only" can be checked before applying.** AWS's side holds only if the subject
  customization (step 4 a) is in place; without it the role refuses every run (fail closed).
- OPS-06's "deploy on every merge to main" is not here: deploys are by hand, with a release tag.

# devops/

Everything the DevOps department owns lives here. The exceptions are files GitHub or Git only read from fixed
places (listed below).

## Contents

| Path | What it is |
|---|---|
| `github/setup-org.sh` | Applies the GitHub settings: org defaults, repo settings, teams and members, deployment environments, labels, rulesets. Safe to re-run |
| `github/ruleset-main.json` | Protection for `main`: PR required, code owner approval, no force push, no deletion. The org owner may bypass it on PRs |
| `github/ruleset-main-ci.json` | `main` requires the `ci-ok` check. No bypass, not even for the owner |
| `github/ruleset-departments.json` | Protection for the 5 department branches: no force push, no deletion |
| `github/ruleset-{ai,devops,frontend}-ci.json`, `github/ruleset-backend-ci.json` | AI, DevOps and Frontend require `ci-ok`; Backend requires `test` (its only PR workflow, `backend-tests.yml`). The org owner may bypass them on PRs. Data-Engineering has none yet |
| `github/ruleset-release-tags-create.json`, `github/ruleset-release-tags-immutable.json` | Release tags `v*` (OPS-15): only org owners create them; nobody moves or deletes them |
| `github/mirror.sh` | The one-time copy from `mmtrabya/AgentForge` (kept for the record) |
| `ci/changed-folders.sh` | CI: which department folders a PR changed |
| `ci/run-project.sh` | CI skeleton for backend/, frontend/, data/: install, lint, test if they exist |
| `ci/gitleaks.toml` | CI secret scan config: default rules plus allowlisted test sentinels |
| `ci/gitleaksignore` | Individual gitleaks findings a person checked and confirmed are not secrets (by fingerprint, with the reason) |
| `security.md` | Security (OPS-11): what runs, where results show up, who handles alerts, the HTTPS model, the same-origin API, and what each department adds |
| `secrets.md` | Secrets management (OPS-05): every secret, where it lives, the `staging`/`production` environments, rotation, leaks |
| `release.md`, `release/` | The release process (OPS-15): version tags, `CHANGELOG.md` (`release/changelog.py`), the pinned backend/frontend commits (`release/sources.env`), the release workflow (`.github/workflows/release.yml`: CI, staging on the runner with `release/smoke.sh`, the production approval) |
| `compose.md` | The local stack (OPS-03): start, stop, reset the data, connect; the API and its two workers; integration day |
| `compose/postgres-initdb/` | First-start init for the local postgres: pgvector, then Data Engineering's `data/db/` SQL |
| `compose/integration-check.sh`, `compose/integration-day.sh` | OPS-03: the end-to-end check of a running stack (design run, compile run, package download, web rewrite; `--kill`: the crash tests), and integration day's one command |
| `compose/ci-sources.sh`, `compose/web-rewrite-check.js` | The compose workflow's helpers: which `backend/`, `frontend/` and `ai/` to build (checkout, input branch, or the pinned commits), and the check that the web image forwards `/api` to the api service |
| `docker/web.Dockerfile` (+ `.dockerignore`) | The web app image, built from `frontend/` (Frontend's code). DevOps-owned |
| `docker/python.Dockerfile` (+ `.dockerignore`), `docker/ai-build-requirements.txt` | The Python images: Backend's code (`backend/`, a named build context) and AI's (`ai/`, installed as a package), with both locks. Targets `api` (`migrate`, `api`), `worker` (`model-init`, `worker`, `compile-worker`), `ai` (monitoring's `ai-metrics`) and `backend-tests` (CI). DevOps-owned |
| `docker/worker_check.py`, `docker/worker_health.py`, `docker/worker-entrypoint.sh` | The worker's startup model check, the two workers' health checks, and the entrypoint that reads the OpenRouter key from its compose secret |
| `demo/` | The demo in GitHub Codespaces or on a laptop: `demo.sh` (one command: DB, migrations, seed, api, workers, web, health table), `post-create.sh`, `fetch-sources.sh`, `seed.py` (the demo project, and AI's seed skills with `demo.sh seed-demo` or `integration-day.sh --seed-demo`; logs in as a demo account), `compose.demo.yaml`. Guide: [docs/devops/demo-codespaces.md](../docs/devops/demo-codespaces.md) |
| `docker/s3tools.Dockerfile` (+ `.dockerignore`), `objectstore/` | The S3 tools image (`objectstore-init`): `s3tool.py` on boto3 (pinned by hash in `requirements.txt`) creates the buckets and the lifecycle rule, runs the smoke test, and backs up and restores buckets |
| `backup/` | Backup, restore and the restore drill (OPS-12): `backup.sh`, `restore.sh`, `drill.sh`, `lib.sh` (shared, with the safety rules), `fingerprint.sql`, and the compose overrides for scratch projects |
| `sandbox/` | The evaluation sandbox (OPS-14): isolated containers for AI-16 benchmark runs and Claude Code / Codex runs (read-only, non-root, limits, internal network whose only exit is an allow-list proxy to the model APIs, keys as compose secrets). `sandbox.sh` builds it, checks its isolation and runs the harness in it; CI: `.github/workflows/sandbox.yml`. [sandbox/README.md](sandbox/README.md) |
| `perf/` | The performance environment (OPS-13): `compose.perf.yaml`, an overlay on `compose.yaml` (fixed limits, fake LLM mode forced and checked in the containers, no egress, Prometheus and Grafana, Locust), and `run.sh`, which runs BE-19's load test at the pinned Backend commit and records the results. The baseline and how to compare runs: [perf/README.md](perf/README.md); CI by hand: `.github/workflows/perf.yml` |
| `scraping/`, `../compose.scraping.yaml` | The scraping network (OPS-09): Data Engineering's crawler in its own image, on `internal` networks shared with no app service, with its own least-privilege database role and S3 key (compose secrets), an egress proxy that refuses private, loopback and link-local addresses (SSRF) as its only way out, and DE-14's daily retention job on a schedule (dry run unless `SCRAPING_RETENTION_APPLY=true`). `scraping.sh` starts it and checks its isolation; CI: `.github/workflows/scraping.yml`. [scraping/README.md](scraping/README.md) |
| `package-retention/`, `../compose.package-retention.yaml`, `docker/package-retention.Dockerfile` | Package retention: the job that deletes skill packages from `skillforge-packages` (keep the last 5 successful versions and every version in use; a takedown in the ledger deletes every version). Reads Backend's database through a read-only role and the ledger through an S3 key that can't write it; dry run unless `--apply`; daily schedule, dry run unless `PACKAGE_RETENTION_APPLY=true`. `test-stack.sh` tests it on a throwaway stack; CI: `.github/workflows/package-retention.yml`. [package-retention/README.md](package-retention/README.md) |
| `aws/` | Staging on AWS (OPS-04): one EC2 instance in eu-north-1 running the compose stack with `deploy/deploy.sh`. `bootstrap.sh` (once, in CloudShell: the state bucket, GitHub's OIDC provider, the deploy role), `secrets.sh` (SecureString parameters), `terraform/` (network with no inbound, the instance, ECR, settings, the deploy document, the budget alarm), `build-images.sh`; workflows `deploy-staging.yml` (off until `AWS_STAGING_ROLE_ARN` exists) and `aws.yml`. Sizing, cost and the steps: [aws/README.md](aws/README.md) |
| `previews/` | Frontend PR previews (OPS-08): each same-repo PR that changes `frontend/` gets `pr-<N>-skillforge-web-preview.<sub>.workers.dev` (a Cloudflare Worker Preview, Workers Free plan, built with OpenNext), which proxies `/api` to staging. The URL is commented on the PR and deleted on close. `wrangler.jsonc`, `open-next.config.ts`, the pinned tool versions; workflow `frontend-preview.yml` (off until the `preview` environment has the Cloudflare secrets). What Frontend and Backend must change, and the setup: [previews/README.md](previews/README.md) |
| `uptime/` | The uptime check of the demo/production environment (OPS-16): `uptime.sh` probes the web host (200 over valid TLS) and the files host (404 on `/`), and sends one Telegram alert and one recovery message; run every 15 minutes by `.github/workflows/uptime.yml`. Guide: [docs/devops/production.md](../docs/devops/production.md#uptime-check) |
| `runbooks/` | What to do when something breaks (OPS-18): `README.md` indexes every alert's runbook; `alerts/` has one per DevOps alert; the demo on Codespaces, a leaked secret, the LLM budget, and `backup-restore.md` (OPS-12) |
| `oncall.md` | Who is on call, severities, response times, escalation, handover, and the status issue (OPS-18) |
| `incidents/` | The incident flow and the blameless postmortem template; postmortems go here (OPS-18) |

## Demo (Codespaces)

See [docs/devops/demo-codespaces.md](../docs/devops/demo-codespaces.md). In short: create a codespace (2-core), let
`post-create.sh` build everything once, then `bash devops/demo/demo.sh`. Without the `OPENROUTER_API_KEY` Codespaces
secret it runs in fake LLM mode. Every port is Private; only port 3000 may be made Public, by hand.
`.github/workflows/devcontainer.yml` checks the dev container; it isn't a required check.

## Production (OPS-16)

See [docs/devops/production.md](../docs/devops/production.md). In short: for the project discussion, the AWS
staging environment (`https://56-228-58-27.sslip.io`, [aws/README.md](aws/README.md)) **is** production: TLS by
Caddy (Let's Encrypt, then ZeroSSL), deploys and the one-command rollback through `deploy-staging`
(action `rollback`), OPS-12's backups as they apply on one host, an uptime check every 15 minutes with Telegram
alerts (`uptime.yml`), what is deferred (domain, CDN: cost; tunnel mode is ready), and the teardown on
15 February 2027 (the discussion is on 21 January).

## Local stack (OPS-03)

See [compose.md](compose.md). In short: `cp .env.example .env`, then `docker compose up -d` from the repo root
starts postgres + pgvector (`127.0.0.1:5433`) and redis (`127.0.0.1:6379`); add `--profile web --build` for the
web app (`127.0.0.1:3000`), `--profile api --build` for the API (`127.0.0.1:8000`, after `migrate`), or
`--profile objectstore --build` for S3-compatible object storage (`127.0.0.1:9000`). Backups:
[runbooks/backup-restore.md](runbooks/backup-restore.md).
`.github/workflows/compose.yml` checks the stack (`stack`), the web image (`web`) and the API image (`api`);
none is a required check. `frontend.yml` runs Frontend's `npm ci`, checks and build.

## Security (OPS-11)

See [security.md](security.md). In short: `.github/workflows/codeql.yml` (CodeQL) and `trivy.yml` (Trivy) report to
the Security tab and are **not** required checks; `trivy-branches.yml` scans PRs into the department branches and
fails on a CRITICAL; `.github/dependabot.yml` opens grouped weekly update PRs for GitHub Actions, `ai/`, `backend/`,
`data/` and `frontend/`; Dependabot alerts, security updates, secret scanning and push protection are on. In a codespace,
Grafana gets its HTTPS settings from `monitoring/compose.monitoring.https.yaml`.

## CI (OPS-02)

`.github/workflows/ci.yml` runs on every PR into `main` or a department branch, and every push to `main`
(`ci-ok` is required on `main`, `AI`, `DevOps` and `Frontend`; `Backend` requires `test`). `data.yml` and
`backend.yml` test against a throwaway pgvector database (`backend.yml` runs Backend's Alembic migrations first)
and fail if any test is skipped. `data.yml`'s `ai-real` job also runs Data Engineering's `ai_real` tests (deselected
in its default run) against `ai/` installed as a package, as `python.Dockerfile` installs it, with no network, and
fails unless at least 7 of them pass. It runs when `data/` or `ai/` changed; when only `ai/` changed, `data.yml`
runs `ai-real` alone:

| Job | What it does |
|---|---|
| `changes` | Finds which department folders changed. A change to the CI itself runs everything |
| `repo-checks` | actionlint, shellcheck on `devops/`, JSON files parse, CODEOWNERS has no errors |
| `secret-scan` | gitleaks over the full history |
| `ai`, `backend`, `frontend`, `data` | That department's workflow, only when its folder changed (`data` also when `ai/` changed, then `ai-real` only) |
| `ci-ok` | Passes when every job above passed or was skipped. **The only required check** |

Each department owns its workflow file together with DevOps (`.github/workflows/<department>.yml`). Every
action is pinned to a commit SHA of a release at least two weeks old; downloaded tools are checked by sha256.

## Changing GitHub settings

Edit the file, then apply it. In Git Bash, from the repo root, as an org owner (gh scopes `repo`, `admin:org`,
`workflow`):

```
devops/github/setup-org.sh --dry-run   # shows what it would change
devops/github/setup-org.sh
```

- **Add or remove a person:** edit `MEMBERS` in `setup-org.sh` and re-run. New people get an org invite. People
  not listed are removed from that team.
- **Change branch protection:** edit the ruleset JSON and re-run. The script updates the ruleset with the same name.
- **CI checks (OPS-02):** required checks live in `ruleset-main-ci.json` (no bypass) and, for the department
  branches, `ruleset-<branch>-ci.json`. Only add a new one after the CI job has run once on a PR into that branch,
  or every PR will wait for a check that never reports. A required check also blocks direct pushes to the branch.

## Files outside devops/

| File | Why it lives there |
|---|---|
| `.github/CODEOWNERS` | GitHub only reads it from the root, `docs/` or `.github/` |
| `.github/pull_request_template.md` | Same three places only |
| `.github/ISSUE_TEMPLATE/` | Issue forms only load from this folder |
| `.github/CONTRIBUTING.md` | GitHub links to it on the new issue and PR pages only from the root, `docs/` or `.github/` |
| `.github/workflows/` | GitHub Actions only runs workflows (and reusable workflows) from here |
| `.github/dependabot.yml` | Fixed location: Dependabot only reads it from there |
| `/.gitignore`, `/.gitattributes` | Git applies them per folder; only the root copy covers the whole repo |
| `/compose.yaml` (OPS-03) | `docker compose up` looks for it in the current folder. Its init script lives in `devops/compose/` |
| `/.env.example` (OPS-03) | Compose reads `.env` from the same folder as `compose.yaml`. Local-dev placeholders only |
| `/.devcontainer/devcontainer.json` | Codespaces and dev container tools only read it from there. Its scripts live in `devops/demo/` |
| `/docs/devops/demo-codespaces.md` | The demo guide, in the shared `docs/` (any department may approve changes) |

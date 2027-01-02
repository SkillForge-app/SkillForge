# Deploying to a Docker Compose host (OPS-07)

How a release tag gets onto a server, and how it comes back off when it is broken. Works on any Linux host, or
Windows with Git Bash, that runs Docker with Compose v2+ and git. No cloud provider is assumed.

**In short:** `bash deploy.sh v0.2.0` on the host (or the `deploy` workflow, over SSH) fetches the tag, builds its
images, backs up and migrates the database, starts the stack with the `production` profile, and waits for every
health check. When the new release is not healthy, it starts the release that was running again, by itself.

| File | What it is |
|---|---|
| [deploy.sh](deploy.sh) | The deploy, on the host: `deploy.sh <tag>`, `deploy.sh rollback`, `deploy.sh status` |
| [compose.production.yaml](compose.production.yaml) | The `production` profile over the root `compose.yaml` (no secrets) |
| [production.env.example](production.env.example) | The settings and secrets the host's `production.env` must have |
| [test-deploy.sh](test-deploy.sh) | Deploys and rolls back a throwaway compose project (local and CI) |
| [../../.github/workflows/deploy.yml](../../.github/workflows/deploy.yml) | Runs `deploy.sh` over SSH on a `v*` tag, behind the `production` approval. **Off** until a host secret exists |
| [../../.github/workflows/deploy-test.yml](../../.github/workflows/deploy-test.yml) | Runs `test-deploy.sh` on PRs that change these files |

## What a deploy does

`deploy.sh <tag>` takes `vX.Y.Z` or `vX.Y.Z-rc.N` (the forms of [release.md](../release.md)). In order:

1. **Fetch the tag** into `repo/`. It must be annotated. The fetch never forces, so a tag that changed upstream
   fails here instead of being deployed (`v*` tags are immutable: the `release-tags-immutable` ruleset).
2. **Check out the release** in `releases/<tag>/`, a git worktree at the tag's commit. Each release has its own
   folder, so the running release's files are never changed underneath it.
3. **backend/ and frontend/** at the commits the release pins in `devops/release/sources.env`, exported the way
   the release workflow builds them (`devops/demo/fetch-sources.sh`). Once they are on `main`, they come from the
   tag itself.
4. **Check `production.env`:** every variable that is empty in the release's `production.env.example` must have a
   value; on Linux the file must not be readable by other users; then `docker compose config --quiet`. No value is
   printed.
5. **Images:** `docker compose build`, tagged with the version (`skillforge-api:0.2.0`, ...). With
   `SKILLFORGE_DEPLOY_REGISTRY=<registry>` it pulls `<registry>/skillforge-api:0.2.0` and the others instead. The
   third-party images are pinned by digest and pulled once.
6. **Back up PostgreSQL:** `pg_dump -Fc` of the running stack's database into `backups/` (the last 5 are kept).
   If the dump fails, nothing has changed and the deploy stops.
7. **Migrations:** the release's `migrate` service (`alembic upgrade head`), once.
8. **`docker compose up`** with the `production` profile, `--remove-orphans`.
9. **Wait until healthy** (up to `SKILLFORGE_DEPLOY_TIMEOUT`, default 600 s): every container running and
   healthy where it has a health check, one-shots exited 0, every `skillforge-*` container on this version's
   image, and the HTTP checks (`api:8000/health` and `web:3000/` on the ports compose publishes) answering 2xx.
   An unhealthy container or a failed one-shot fails at once.
10. **Knowledge base (real pipeline mode only, `SKILLFORGE_PIPELINE=real`):** without chunks, every design has no
   passages, so no references and no sources. So deploy.sh loads Data Engineering's starter set, AI's 71 reviewed
   fixture passages with their vectors (no model, no network), **only if the knowledge base shows no chunk**:
   `python -m skillforge_data.seed_knowledge --apply --if-empty`, in a one-off container of the worker image, with
   the release's `data/` mounted read-only and the worker's own `DATABASE_URL`. A knowledge base with chunks (an
   earlier deploy's seed, a crawl) is left as it is, so nobody runs it by hand. Then the running worker checks
   what retrieval sees (`worker_check.py --require-knowledge`: the read-only role and the view). If the check
   fails, the deploy fails and rolls back, like a failed health check. Fake mode skips this step, and so does a
   release from before it (with a warning). Before the first crawl into that database, remove the seed
   (`data/docs/runbook.md`, "Starter knowledge base").
11. **Record:** `state/previous` becomes the tag that was running, `state/current` the new one, and a line goes
   into `state/history.tsv`. Releases other than current and previous are removed, with their images.

Nothing on the running stack changes before step 7. Exit codes: **0** deployed and healthy; **1** refused or failed
before the running stack changed; **2** not healthy, rolled back, and the previous tag is healthy; **3** not
healthy and no healthy rollback (no previous tag, or it failed too): someone must look.

The host's folder (`SKILLFORGE_DEPLOY_DIR`, default `~/skillforge`):

```
repo/              the clone deploy.sh fetches tags into
production.env     settings and secrets (chmod 600), never in git
releases/<tag>/    the current and previous releases' checkouts
state/             current, previous, history.tsv, and the lock while a deploy runs
backups/           pg_dump before each deploy's migrations
logs/              one log per run
```

## Rollback

**Automatic.** When anything from step 7 on fails, `deploy.sh` starts the tag that was running again from its
own checkout and images (`--no-build`), **without its migrations**, and checks it the same way. It prints the
containers and their last log lines first, and the run's log stays in `logs/`.

**By hand:** `bash deploy.sh rollback` starts `state/previous` again, without its migrations, and then `current`
and `previous` swap. To go further back, deploy an older tag: it is built again if its images were pruned.

### Migrations and rollback

Migrations are **not undone**: a rollback starts the older code against the schema the newer release left. The
older `migrate` is skipped because an older Alembic refuses a schema revision it doesn't know. So every release's
migrations must be **backward compatible** with the release before it ("expand, then contract"):

- Add columns and tables, nullable or with a default. Don't rename or drop in the same release that stops using
  them: drop them one release later.
- Don't change what an existing column means.

When a release can't follow that, roll back by restoring the dump taken before its migrations, with the
`devops/backup/restore.sh` runbook ([backup-restore.md](../runbooks/backup-restore.md)). It loses whatever was
written after the deploy.

## Host setup (once)

1. **Docker** with Compose v2+ and **git**. On Windows: Docker Desktop and Git for Windows; run everything in Git
   Bash.
2. **A deploy user** that may run Docker (on Linux, in the `docker` group) and owns `~/skillforge`.
3. **The clone:** the repository is public, so no key is needed to read it:
   `git clone https://github.com/SkillForge-app/SkillForge.git ~/skillforge/repo`
4. **`production.env`:** copy [production.env.example](production.env.example) to `~/skillforge/production.env`,
   `chmod 600` it, and fill it in with values made for production (`openssl rand -hex 32`), never ones from
   `.env.example`. The stack's secrets live in this file on the host and nowhere else ([secrets.md](../secrets.md)).
   `APP_ENV` is `production` (or `staging`) and `PUBLIC_BASE_URL` the https address of the site: Backend then
   refuses to start on an incomplete or invalid setting (both login secrets at least 32 bytes and different, an
   https `S3_PUBLIC_ENDPOINT` in production), and deploy.sh rolls back. deploy.sh itself refuses to deploy (exit 1,
   nothing changed) unless `APP_ENV` is exactly `staging` or `production`, in this file or, when set there, in the
   shell that runs it.
5. **After the first deploy:** `data/db/roles-local.sql` creates the read-only role `skillforge_ai_reader` with its
   local password. Set the production one (`AI_READER_PASSWORD`) on it once, typed at the prompt so it isn't in
   the shell history:
   `docker exec -it skillforge-postgres-1 psql -U skillforge -d skillforge -c '\password skillforge_ai_reader'`
6. **HTTPS:** every port is published on 127.0.0.1 only. A reverse proxy on the host (Caddy, nginx, ...) serves the
   web app on `WEB_PORT` and the package downloads on `S3_PORT` (`S3_PUBLIC_ENDPOINT`) over HTTPS.

For the workflow (next section), also:

7. **SSH:** an SSH server, and the workflow's public key in the deploy user's `~/.ssh/authorized_keys`. Use a key
   made for this only (`ssh-keygen -t ed25519 -f skillforge-deploy -N ''`); its private half goes into GitHub and
   is then deleted. On **Windows** (OpenSSH Server), set its default shell to Git Bash so `bash -s` works:
   `New-ItemProperty -Path HKLM:\SOFTWARE\OpenSSH -Name DefaultShell -Value 'C:\Program Files\Git\bin\bash.exe' -PropertyType String -Force`

## The deploy workflow

[deploy.yml](../../.github/workflows/deploy.yml) runs on every pushed `v*` tag, and from **Actions → deploy →
Run workflow** with a tag under "Use workflow from" (it refuses a branch).

- **`gate`:** checks the tag's form. If the repository secret `PRODUCTION_SSH_HOST` doesn't exist, it stops there
  with a notice: **the workflow is off**, and nothing waits for approval. Otherwise it waits until the release
  workflow's `staging` job has passed on the same tag ([release.md](../release.md)).
- **`deploy`:** environment `production`, so it **waits for a reviewer's approval** (the same reviewers as the
  release). Then it runs `ssh <host> 'bash -s -- <tag>' < devops/deploy/deploy.sh`: the host runs the deploy script
  from the tag being deployed. The job fails on any non-zero exit, and says whether the host rolled back.

The release workflow's own `production` job still publishes the GitHub Release; this workflow deploys. Each has its
own approval.

### Turning it on

Repository → **Settings** → **Secrets and variables** → **Actions**:

| Secret | Where | Value |
|---|---|---|
| `PRODUCTION_SSH_HOST` | **Repository** secret: the on/off switch (`gate` has no environment, so it can only see repository secrets). An address, not a credential | `deploy@host.example.org`, or `ssh://deploy@host.example.org:2222` for another port |
| `PRODUCTION_SSH_KEY` | **Environment** `production` | The private key from step 7 |
| `PRODUCTION_SSH_KNOWN_HOSTS` | **Environment** `production` | The host's public key line, under the name in `PRODUCTION_SSH_HOST`: `ssh-keyscan -t ed25519 host.example.org` (`-p 2222` for another port). Check its fingerprint (`ssh-keygen -lf <file with that line>`) against the host's own (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`, run on the host) before saving it |

To turn it off again, delete `PRODUCTION_SSH_HOST`.

## Testing

`bash devops/deploy/test-deploy.sh` (Docker must be running; about 3 minutes). It builds a toy stack with
SkillForge's shape (postgres, a one-shot `migrate`, an HTTP app with a health check, `skillforge-*` images per
version) in a scratch git repository, tags six releases (two good, three broken in different ways, one more good),
and deploys them with this `deploy.sh` into a scratch folder: refusals, upgrade, the three rollbacks, a manual
rollback, the stdin form the workflow uses, pruning, and pulling from a registry. Two more releases test the
real-mode knowledge step, with a fake `python` in the toy image: a seed that leaves the knowledge base empty rolls
back, an empty one is seeded once, and fake mode or an older release skips the step. The `worker` job of
`compose.yml` runs the real seed and check against the full stack. It also checks that SkillForge's
`compose.yaml` renders with the production overlay. It removes everything it made.

Recorded on 14 Dec 2026 on Windows 11 with Docker Desktop (Engine 29.9.3, Compose v5.7.0) and Git Bash: all
checks passed. The
registry check is skipped there (Docker Desktop's daemon can't reach a registry published on 127.0.0.1); the
`deploy-test` workflow runs it on Linux.

## What this does not do

- **No zero-downtime switch:** `compose up` recreates the changed containers, so the site is down for a few
  seconds while they restart. Blue-green or rolling deploys need a proxy that switches between two stacks
  (OPS-16).
- **No image registry yet:** the host builds the images. `SKILLFORGE_DEPLOY_REGISTRY` is ready for when the
  release workflow pushes them (OPS-16).
- **Not tested on a real server:** the deploy has run on the toy project above. The first real host deploy is
  still to do, and no real SkillForge release has been deployed with it yet.
- **One host.** Managed PostgreSQL, Redis and object storage (the plan's other OPS-07 items) are not used; the
  stack's own containers are.

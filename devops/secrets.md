# Secrets management (OPS-05)

Every secret the stack needs, where it lives, how to rotate it, and what to do when one leaks.

**The rule: no secret value is ever in the repository.** Not in code, `.env.example`, compose files, workflows,
docs, tests or PR comments. The repository is public, so anything pushed is known to everyone. Code reads secrets
from environment variables. A secret is stored in one of the places below, and never anywhere else.

There is no cloud account (the demo runs on GitHub Codespaces), so the secret manager is GitHub: Codespaces
secrets for codespaces, and environment secrets for Actions.

## Where secrets live

| Store | What goes there | Who can read it |
|---|---|---|
| **Your machine:** `ai/.env` or your shell | Provider keys for local AI work (`OPENROUTER_API_KEY`, ...). The Telegram values go in the shell only (`read -rs`), never in a file | You |
| **Your machine:** root `.env` | Only compose's local placeholders (copied from `.env.example`). **Never a real key:** `demo.sh` and `monitor.sh` refuse to start when `.env` holds `OPENROUTER_API_KEY` or an `ONCALL_TELEGRAM_` line | You |
| **Codespaces secrets** (user level) | The demo's OpenRouter key and the on-call Telegram values, for your own codespaces | You. GitHub injects them into the codespaces of the repositories you choose, when a codespace starts |
| **Actions environment secrets** (`staging`, `production`) | The deployed stack's secrets, once a deploy job exists (OPS-16). The `deploy` workflow (OPS-07) reads `PRODUCTION_SSH_KEY` and `PRODUCTION_SSH_KNOWN_HOSTS` from `production`. **Empty today:** none is added yet | Only jobs that name that environment. `production` jobs wait for approval and run only from `main` or a `v*` tag |
| **The Compose host's `production.env`** | With the `deploy` workflow (OPS-07): the stack's settings and secrets, in a `chmod 600` file on the host, never in GitHub ([deploy/README.md](deploy/README.md)) | The host's deploy user and root |
| **Compose secrets** | Not a store, a way in: compose copies an environment variable into `/run/secrets/<name>` inside one container, so the value is not in `docker inspect` (`environment:` and `env_file:` are) | That one container |

Every `.env` file is git-ignored: the root `.gitignore` ignores `.env` and `.env.*` (except `.env.example`) in
every folder, and `ai/.gitignore` and `data/.gitignore` repeat it. `git check-ignore -v` confirms it for `.env`,
`ai/.env`, `data/.env`, `backend/.env` and `frontend/apps/web/.env.local`. Only the three `.env.example` files are
tracked.

CI needs no secret: its only token is the automatic `github.token`, read-only by default (`setup-org.sh` sets
`default_workflow_permissions=read`). The live-model tests in `ai/` skip without a key, so CI never spends money.
PRs from forks never get secrets.

## Inventory

### Real secrets

| Name | What it is | Read by | Local | Codespace | `staging` / `production` | Owner |
|---|---|---|---|---|---|---|
| `OPENROUTER_API_KEY` | Claude models through OpenRouter: every Claude role in `ai/core/llm/models.yaml` | `ai/core/llm/config.py` (the AI gateway, which also loads `ai/.env`); in the worker container, `devops/docker/worker-entrypoint.sh` from the compose secret `openrouter_api_key` (`devops/demo/compose.demo.yaml`); `devops/demo/demo.sh` checks it is set | `ai/.env` or the shell | Codespaces secret. **The demo key, with a small credit limit, never the main key** | Environment secret, a separate key per environment | DevOps (key owner, OPS-17) |
| `ANTHROPIC_API_KEY` | Optional: Anthropic's own API, the fallback hop when OpenRouter is down (the `# direct:` lines in `models.yaml`) | `ai/core/llm/config.py`; `python -m core.ops check` warns when it is missing | `ai/.env`, if you use it | Not used | Environment secret, if the fallback is wanted | AI |
| `OPENAI_API_KEY` | Optional: only if the embedding role is switched to the hosted OpenAI model. The default is a local model with no key | `ai/core/llm/config.py` | `ai/.env`, if you use it | Not used | Not used | AI |
| `BRAVE_SEARCH_API_KEY` | Optional: only with `SKILLFORGE_SEARCH=brave` | `ai/core/knowledge/search.py`, `ai/core/ops/settings.py` | Shell or `ai/.env`, if you use it | Not used | Environment secret, if Brave search is used | AI |
| `SKILLFORGE_PGVECTOR_DSN` | The AI's read-only database connection: holds the `skillforge_ai_reader` role's password | `ai/core/knowledge/store.py` | Shell; the local role's password is a placeholder (below) | Not used yet | Environment secret, with a newly generated password | AI (role: Data Engineering) |
<<<<<<< HEAD
| `ONCALL_TELEGRAM_BOT_TOKEN` | The on-call bot's token, for Alertmanager and the uptime check | Alertmanager, from the compose secret `telegram_bot_token` (`devops/monitoring/compose.monitoring.yaml`); `devops/monitoring/monitor.sh` checks it; `devops/uptime/uptime.sh` in `.github/workflows/uptime.yml` (OPS-16) | Shell only | Codespaces secret | **Repository** Actions secret, for `uptime.yml` (its schedule names no environment: [production.md](../docs/devops/production.md#uptime-check)); environment secret, once monitoring is deployed | DevOps (OPS-10) |
| `ONCALL_TELEGRAM_CHAT_ID` | The on-call group's chat id. Not a credential, but kept with the token: with both, anyone can post to the group | As above (`telegram_chat_id`) | Shell only | Codespaces secret | As above: repository Actions secret for `uptime.yml`; environment secret | DevOps (OPS-10) |
| `JWT_SECRET_KEY` | Signs the API's access tokens (at least 32 bytes) | `backend/app/core/config.py`, `security.py` (the `Backend` branch) | Backend's own setup | Not wired yet | Environment secret | Backend |
| `SESSION_SECRET_KEY` | Signs the OAuth login session | `backend/app/core/config.py`, `routes/auth.py` | Backend's own setup | Not wired yet | Environment secret | Backend |
=======
| `ONCALL_TELEGRAM_BOT_TOKEN` | The on-call bot's token, for Alertmanager | Alertmanager, from the compose secret `telegram_bot_token` (`devops/monitoring/compose.monitoring.yaml`); `devops/monitoring/monitor.sh` checks it | Shell only | Codespaces secret | Environment secret, once monitoring is deployed | DevOps (OPS-10) |
| `ONCALL_TELEGRAM_CHAT_ID` | The on-call group's chat id. Not a credential, but kept with the token: with both, anyone can post to the group | As above (`telegram_chat_id`) | Shell only | Codespaces secret | Environment secret | DevOps (OPS-10) |
| `JWT_SECRET_KEY` | Signs the API's access tokens (at least 32 bytes, different from the session key) | `backend/app/core/config.py`, `security.py`, `production_config.py`; `compose.yaml` passes it to the `api` service's environment | Placeholder in `.env.example` (below) | The same placeholder (`demo.sh` copies `.env.example`) | Generated by `devops/aws/secrets.sh` (SSM SecureString), written to `production.env` (`devops/deploy/production.env.example`) | Backend |
| `SESSION_SECRET_KEY` | Signs the OAuth login session (at least 32 bytes, not `JWT_SECRET_KEY`'s value) | `backend/app/core/config.py`, `main.py`, `routes/auth.py`, `production_config.py`; `compose.yaml` passes it to the `api` service's environment | Empty: outside `APP_ENV=staging`/`production` Backend needs it only for OAuth logins, which aren't configured locally | Empty, as locally | Generated by `devops/aws/secrets.sh`, independently of `JWT_SECRET_KEY`, written to `production.env` | Backend |
>>>>>>> origin/DevOps
| `GITHUB_CLIENT_SECRET`, `GOOGLE_CLIENT_SECRET` | The OAuth apps' secrets. Their `..._CLIENT_ID`s are not secret: environment **variables** | `backend/app/core/config.py`, `oauth.py` | Backend's own setup | Not wired yet | Environment secret (the ids: environment variable) | Backend |
| `RULESET_READ_TOKEN` | A fine-grained token of an org owner: `SkillForge` repository only, **Administration: read-only**, nothing else. Lets the release tag check see the `release-tags-create` ruleset's bypass list | `devops/release/verify_tag.py`, from `release.yml` (`meta`) and `deploy-staging.yml` (`gate`), in that one step | Not used | Not used | **Repository** secret (both jobs that read it have no environment) | DevOps ([release.md](release.md#tag-trust)) |
| GitHub tokens (`gh` login, personal access tokens) | A person's access to GitHub | `gh`, `git` | The person's keyring | The codespace's own token | Not used: Actions uses `github.token` | That person |

**Backend's two login keys are wired as environment variables** (#177): `compose.yaml` gives only the `api`
service `JWT_SECRET_KEY` and `SESSION_SECRET_KEY`, from `.env` locally and from `production.env` on a
`deploy.sh` host (staging: SSM, `devops/aws/secrets.sh`). With `APP_ENV=staging` or `production`, Backend refuses
to start unless both are at least 32 bytes and differ (`production_config.py`). An environment variable is part
of the container's configuration, so both are visible to `docker inspect` on the host; moving them to compose
secrets like the worker's OpenRouter key (`devops/docker/worker-entrypoint.sh`) is a possible follow-up, not done
yet. The OAuth client secrets are not wired: no provider is configured.

### Local placeholders (not secrets)

These are in `.env.example` and `data/db/roles-local.sql` on purpose. They work only for services bound to
`127.0.0.1` on your own machine, and are never used anywhere else.

| Name | Read by | In `staging` / `production` |
|---|---|---|
| `POSTGRES_PASSWORD` | `compose.yaml` (`postgres`, and `DATABASE_URL` for `migrate` and `api`); `data/.env.example`'s `DATABASE_URL` | Environment secret, newly generated |
| `S3_ACCESS_KEY`, `S3_SECRET_KEY` | `compose.yaml` (`objectstore`, `objectstore-init`); `data/skillforge_data/storage/s3.py` | Environment secrets, newly generated |
| `S3_LEDGER_ACCESS_KEY`, `S3_LEDGER_SECRET_KEY` | `compose.yaml` (`objectstore`, which turns them into the `ledger-writer` identity; `objectstore-init`, which checks it); later the ledger's writer | Environment secrets, newly generated, different from `S3_ACCESS_KEY` |
| `GRAFANA_ADMIN_PASSWORD` | `devops/monitoring/compose.monitoring.yaml` (Grafana's admin pages) | Environment secret, newly generated |
| `skillforge_ai_reader`'s password | `data/db/roles-local.sql`, then `SKILLFORGE_PGVECTOR_DSN` | Environment secret, newly generated (a production roles file without a password) |

A placeholder is never copied to a deployed environment. Generate a new value for each environment, for example
with `openssl rand -base64 32`, straight into the secret's form: not into a file, a chat or a ticket.

## GitHub environments

Created on 5 Dec 2026, and in `devops/github/setup-org.sh` (section "Environments"), so a re-run puts them back:

| Environment | Approval | Branches that may deploy |
|---|---|---|
| `staging` | None | Any |
| `production` | One of `zaid2658a-debug` (the lead) or `engyousefk04-dot` (the on-call backup) must approve each deployment (`PRODUCTION_REVIEWERS` in `setup-org.sh`). Self-review is allowed, so either can deploy while the other is away | `main`, and release tags `v*` (OPS-15, [release.md](release.md)) |

A deploy job (OPS-16) names its environment and reads that environment's secrets:

```yaml
deploy:
  environment: production   # waits for approval; refused from anything but main or a v* tag
  runs-on: ubuntu-24.04
  steps:
    - run: ./deploy.sh
      env:
        OPENROUTER_API_KEY: ${{ secrets.OPENROUTER_API_KEY }}
```

An environment secret overrides a repository secret of the same name. Keep secrets at environment level, so a job
that names no environment gets none.

## Secrets to add by hand

Nobody adds a secret value through the CLI or a script: the forms below take it directly.

**Now, for the Codespaces demo (each optional):**

| Name | Where (github.com) | Without it |
|---|---|---|
| `OPENROUTER_API_KEY` (the demo key) | Your profile picture → **Settings** → **Codespaces** → **Secrets** → **New secret**. **Repository access:** `SkillForge-app/SkillForge` only | The demo runs in fake LLM mode |
| `ONCALL_TELEGRAM_BOT_TOKEN` | Same page, same repository access | Monitoring in a codespace has no on-call channel |
| `ONCALL_TELEGRAM_CHAT_ID` | Same page, same repository access | As above |

A codespace gets new or changed secrets only when it starts: restart it after adding one.

**Before the next release tag or staging deploy of a tag:** `RULESET_READ_TOKEN`, a repository secret (repository →
**Settings** → **Secrets and variables** → **Actions** → **New repository secret**). Make the token first: your profile
picture → **Settings** → **Developer settings** → **Fine-grained tokens** → **Generate new token**; resource owner
`SkillForge-app`, **Only select repositories:** `SkillForge`, **Repository permissions → Administration: Read-only**,
nothing else, an expiry within a year. Without it, `meta` and `gate` stop every tag and say why
([release.md](release.md#tag-trust)).

**With the first deploy job (OPS-16), not before** (a secret nothing reads is one more copy to rotate). For each
environment: repository → **Settings** → **Environments** → `staging` or `production` → **Environment secrets** →
**Add environment secret**:

`OPENROUTER_API_KEY`, `POSTGRES_PASSWORD`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_LEDGER_ACCESS_KEY`,
`S3_LEDGER_SECRET_KEY`, `GRAFANA_ADMIN_PASSWORD`,
`ONCALL_TELEGRAM_BOT_TOKEN`, `ONCALL_TELEGRAM_CHAT_ID`, `JWT_SECRET_KEY`, `SESSION_SECRET_KEY`,
`GITHUB_CLIENT_SECRET`, `GOOGLE_CLIENT_SECRET`, and `SKILLFORGE_PGVECTOR_DSN` (plus `ANTHROPIC_API_KEY` or
`BRAVE_SEARCH_API_KEY` if those are used). `GITHUB_CLIENT_ID` and `GOOGLE_CLIENT_ID` go under **Environment
variables** instead.

## Rotation

Rotate a secret right away when it leaks (next section), when someone who could read it leaves the team, and
otherwise every 90 days for the provider keys and the Telegram token. The order is always the same:
**make the new one, switch everything to it, check it works, then revoke the old one.**

### OpenRouter key

1. **Make the new key.** openrouter.ai → **Settings** → **API Keys** → **Create Key**. Give it a name that says
   which one it is (the demo key, the main key, an environment) and the same **credit limit** as the old key. The
   demo key's limit is small on purpose; it is what caps a mistake. Copy the key once, straight into step 2.
2. **Put it everywhere the old one is.**
   - Demo: github.com → **Settings** → **Codespaces** → **Secrets** → `OPENROUTER_API_KEY` → **Update**.
   - Local AI work: edit the `OPENROUTER_API_KEY=` line of `ai/.env` in your editor (not with `echo`, which puts it
     in the shell history).
   - Deployed (later): the environment secret, in `staging` and `production`.
3. **Restart what uses it.** Restart the codespace (secrets arrive only at start), then `bash devops/demo/demo.sh`:
   its `llm` row must say LIVE. Locally, in `ai/`: `uv run python -m core.ops check` must not report the key as
   missing.
4. **Prove it works:** make one live skill in the demo. The call appears on the **new** key's activity page.
5. **Revoke the old key:** OpenRouter → **API Keys** → the old key → **Delete**. Look at its activity first: spend
   you don't recognise means it was used, so handle it as a leak.
6. If the credit limit changed, set `DEMO_KEY_LIMIT_USD` in `.env` to the new limit and run
   `bash devops/monitoring/monitor.sh up`, so `OpsDemoKeySpendHigh` still warns at 80%.

### The others

| Secret | Rotate it with | Then |
|---|---|---|
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `BRAVE_SEARCH_API_KEY` | The provider's console: create a key, update the store, delete the old key | `uv run python -m core.ops check` in `ai/` |
| `ONCALL_TELEGRAM_BOT_TOKEN` | @BotFather → `/revoke` for the bot (the old token stops at once) → the new token into the Codespaces secret or shell, and the repository secret (`gh secret set ONCALL_TELEGRAM_BOT_TOKEN`) | `monitor.sh up`, then `monitor.sh test`: the test alert must arrive |
| `ONCALL_TELEGRAM_CHAT_ID` | Changes only if the group is recreated | `monitor.sh chat-id` finds the new one |
| `JWT_SECRET_KEY`, `SESSION_SECRET_KEY` | A new random value in the environment secret, then redeploy | Everyone is logged out: Backend decides when |
| `GITHUB_CLIENT_SECRET`, `GOOGLE_CLIENT_SECRET` | The OAuth app's settings (GitHub: Developer settings → OAuth Apps; Google Cloud console → Credentials): add a new secret, update, redeploy, delete the old one | Log in once with each provider |
| `POSTGRES_PASSWORD`, `S3_*`, `GRAFANA_ADMIN_PASSWORD` (deployed only) | Change it in the service first (for Postgres, `ALTER ROLE`), then the environment secret, then redeploy | The service's health check |
| GitHub tokens | The person's Settings → Developer settings → tokens. Prefer fine-grained tokens with an expiry date | — |

The local placeholders are not rotated: they protect nothing outside your machine.

## When a key leaks

Follow [runbooks/leaked-secret.md](runbooks/leaked-secret.md). In short:

1. **Rotate it at the provider first** (above). That is what makes it safe; deleting it from Git does not, because
   the repository is public and its history is copied.
2. Update every store that holds it, and restart what uses it.
3. Then remove it from where it shows: a new commit, or edit the comment. **No history rewrite or force push
   without the DevOps lead's OK.**
4. Close the alert (Security → Secret scanning → "Revoked"), and declare an incident
   ([incidents/README.md](incidents/README.md)): a real leaked secret always gets a postmortem.
5. Check the provider's usage for spend or messages you can't explain, and say so in the incident.

## How OPS-05's "done when" is met

**Done when: secret scanning is enabled in CI.**

- **The check:** the `secret-scan` job in [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) runs gitleaks
  8.30.1 (downloaded, checked by sha256) over the whole history being merged, with
  [`ci/gitleaks.toml`](ci/gitleaks.toml) and the reviewed exceptions in [`ci/gitleaksignore`](ci/gitleaksignore).
- **When it runs:** every PR into `main` or a department branch, and every push to `main`.
- **It blocks:** `ci-ok` needs `secret-scan`, and `ci-ok` is required on `main` by the `main-ci` ruleset
  ([`github/ruleset-main-ci.json`](github/ruleset-main-ci.json)), which nobody can bypass, the owner included.
- **It works:** on `main`, CI run
  [47538238545](https://github.com/SkillForge-app/SkillForge/actions/runs/47538238545) (5 Dec 2026, commit
  `419a846`): `secret-scan` and `ci-ok` passed.
- **Before a push, too:** GitHub secret scanning and push protection are on (`setup-org.sh`; checked through the
  API on 5 Dec 2026). Push protection rejects a push that contains a known secret format. Results:
  [security.md](security.md).
- **LLM keys stay out of the repository:** every `.env` is git-ignored; `ai/.env.example` has empty key values;
  `demo.sh` and `monitor.sh` refuse to run when the root `.env` holds a key; and keys reach containers only as
  compose secrets.

Run the scan locally the way CI does before pushing:

```bash
gitleaks git --log-opts=HEAD --config devops/ci/gitleaks.toml \
  --gitleaks-ignore-path devops/ci/gitleaksignore --redact --no-banner .
```

## Follow-ups

- **Backend:** when login is wired into `compose.yaml`, pass its four secrets as compose secrets and list their
  names in an `.env.example` (above).
- **AI:** `BRAVE_SEARCH_API_KEY` is read by `ai/core/knowledge/search.py` but missing from `ai/.env.example`.
- **OPS-16:** the first deploy job uses the `staging` and `production` environments, and the environment secrets
  are added then.
- **OPS-07:** the `deploy` workflow is off until the repository secret `PRODUCTION_SSH_HOST` exists. That one is
  a repository secret, not an environment one, because it is the on/off switch and the job that checks it names
  no environment. It is an address, not a credential: the key is the `production` environment secret
  `PRODUCTION_SSH_KEY` ([deploy/README.md](deploy/README.md), "Turning it on").
- To change who may approve `production` deployments, edit `PRODUCTION_REVIEWERS` in `setup-org.sh` and re-run it.

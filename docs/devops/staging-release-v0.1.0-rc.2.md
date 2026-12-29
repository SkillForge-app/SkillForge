# First staging release: v0.1.0-rc.2

The plan for the first release deployed to AWS staging (OPS-04): its tag, how to cut it, its release notes, and
the checks to run once it is deployed. **Nothing here has run yet:** no tag, no changelog PR, no deploy.

- Process: [devops/release.md](../../devops/release.md). Deploy: [devops/aws/README.md](../../devops/aws/README.md),
  step 8. Host script: [devops/deploy/deploy.sh](../../devops/deploy/deploy.sh).
- Staging: `https://56-228-58-27.sslip.io` (web), `https://files-56-228-58-27.sslip.io` (package downloads).
  Elastic IP `56.228.58.27`.

## The tag: `v0.1.0-rc.2`

- deploy.sh deploys only tags that contain `compose.yaml`, `devops/deploy/compose.production.yaml` and
  `devops/deploy/production.env.example`, which arrived with OPS-07 (#137). The SSM deploy document also reads
  `devops/deploy/deploy.sh` from the tag. `v0.1.0-rc.1` (5 Dec, commit `0115aef`) is older than OPS-07, so
  neither can deploy it.
- There is no final release yet, so the version stays `0.1.0`, and release candidates come first
  (release.md): the next rc is **`v0.1.0-rc.2`**. rc.2 is checked through the API only. The browser checks wait
  for the Frontend wiring, in **`v0.1.0-rc.3`**. So `v0.1.0` comes once rc.3 passes on staging, through its own
  changelog PR (release.md step 7).
- **Tag the `Release v0.1.0-rc.2` merge commit on `main`.** That commit will contain #159, #162 and OPS-07, and
  `deploy-staging` runs only from `main` (AWS trusts only `main`).

## Before you start

1. **#159 (AI → main) and #162 (DevOps → main) are merged**, each with a merge commit, and CI on `main` is green.
   #159 is in: merged 28 Dec 2026 as `e3b3083`. #162 is still open. Besides #163 (security group descriptions)
   it now carries #169, #173, #176, #177, #178 and #179. The DevOps freeze ends when #162 lands.
2. **The source pins are set, and need no change for rc.2.** Since #177, `devops/release/sources.env` pins
   Backend **`ff14b2e`** (`ff14b2e6c79ad5001b790baf61d65ab07093fceb`, BE-14 #172, the Backend head on 27 Dec).
   That replaces the OPS-03 pin `6401120`, which let anyone list every project and download every package without
   a token. Frontend stays at **`4259274`** (`42592741beecb546f6393c5966d5c9218eb077f0`). `ff14b2e` contains
   Backend #160 (`684651f`, the ledger replay foreign-key fix) and `backend.app.services.moderation_ledger`. That is
   the module #161's API-image check imports, so the check no longer stops a restore. `ff14b2e` needs AI's
   `screen_spec` (`ai/` from AI-06, on main since #96). With an older `ai/`, compile answers 503.
3. **The #177 settings exist in AWS, before the first `deploy-staging`.** In CloudShell, on an up-to-date
   checkout of `main` (after #162 lands, never from a branch). The steps are in
   [README step 6](../../devops/aws/README.md#6-cloudshell-secrets-then-terraform):
   ```bash
   bash devops/aws/secrets.sh          # creates /skillforge/staging/env/SESSION_SECRET_KEY; keeps every existing secret
   bash devops/aws/secrets.sh --list   # names and dates only: SESSION_SECRET_KEY is listed
   cd devops/aws/terraform             # with the exports from README step 6
   terraform plan -var-file=staging.tfvars -out=/tmp/skillforge.tfplan
   #   review the plan BEFORE applying:
   #   - staging already applied: it adds two String parameters, /skillforge/staging/env/APP_ENV ("production")
   #     and /skillforge/staging/env/PUBLIC_BASE_URL ("https://56-228-58-27.sslip.io"), and changes nothing else
   #   - first apply: 43 resources (README step 6), these two included
   #   anything destroyed or replaced: stop and ask DevOps
   terraform apply /tmp/skillforge.tfplan
   ```
   Without these, `deploy.sh` refuses the host before it changes anything (exit 1).
   `production.env.example` now requires `APP_ENV`, `PUBLIC_BASE_URL` and `SESSION_SECRET_KEY`. Backend at
   `APP_ENV=production` also refuses to start with an empty `SESSION_SECRET_KEY` or an http `PUBLIC_BASE_URL`.
4. **The host has been checked:** [README step 7](../../devops/aws/README.md#7-check-the-host) passes. Before the
   first deploy, `https://56-228-58-27.sslip.io` should answer 502 with a valid certificate.

### Staging deploys are manual, by design (OPS-06)

OPS-06 as written in [devops/go-live.md](../../devops/go-live.md) asks for a deploy on every merge to `main`. For
staging that is **replaced, not postponed**. Staging is deployed only when someone runs **Actions → deploy-staging**
from `main` with a release tag. No workflow deploys on merge, and this release adds none. The reasons:

- **A merge to `main` is not a release.** `backend/` and `frontend/` aren't on main. What gets built comes from
  `devops/release/sources.env`, which changes only in a changelog PR. A tag fixes the code and both pins. It is
  annotated, immutable and created by an org owner, and `verify_tag.py` checks it before anything runs.
- **A tag is tested before staging sees it.** The release workflow's `staging` job starts the whole stack on the
  runner and runs `smoke.sh`. Then the release waits for the `production` approval (step 3 below). Deploying each
  merge would skip both.
- **One small host, no high availability.** It is one t3.small with 2 GiB. A deploy builds and pushes about 3.5 GB
  of images and runs migrations, and the `pg_dump` taken before them sits on the same disk. A failed first deploy
  ends in exit 3, and someone has to look in Session Manager. Every department merge would start one.
- **Staging is public, and anyone can sign up.** What runs there should be something a person chose.

What gates a staging deploy today:
- The run has to come from `main`. AWS's OIDC trust and the `staging` environment's branch policy both require it.
- The tag check has to pass.
- **An approval.** The `staging` environment requires a reviewer, `zaid2658a-debug` or `engyousefk04-dot`
  (checked 28 Dec 2026 with `gh api repos/SkillForge-app/SkillForge/environments/staging`). deploy-staging's
  `staging` job waits under Review deployments → staging → Approve. Every action waits there: a tag, `rollback`
  and `status`. Self-review is allowed, so a reviewer can approve a run they started.
  **"Allow administrators to bypass" is on**, so an admin can skip the approval in an emergency.
- By process only: the tag's release run is green and approved (step 3) first. deploy-staging doesn't check this.

## How to cut and deploy it

```bash
# 1. Changelog PR into main, from an up-to-date main
git fetch origin
git switch -c release-v0.1.0-rc.2 origin/main
python3 devops/release/changelog.py update v0.1.0-rc.2     # writes the section: every PR so far (128 once #162 lands)
#    paste the "Highlights" block below under the section's heading; keep every generated ([#N](…)) line
#    sources.env already pins Backend ff14b2e and Frontend 4259274 (#177): no change for rc.2
bash devops/release/sources.sh                             # both pins print; it refuses short or missing SHAs
python3 devops/release/changelog.py check v0.1.0-rc.2 --rev HEAD
git commit -am "Release v0.1.0-rc.2: changelog and source pins"
git push -u origin release-v0.1.0-rc.2
gh pr create --base main --title "Release v0.1.0-rc.2" --body "…"
#    after approvals and green CI: merge with a merge commit (never squash)
gh pr merge <N> --merge
#    if anything else reached main while it was open: run `update` again first, or `meta` fails

# 2. Tag the merge commit (org owners only; v* tags can never be moved or deleted)
git fetch origin
git log -1 --format='%H %s' origin/main                    # must be "Release v0.1.0-rc.2 (#N)"
git tag -a v0.1.0-rc.2 -m "v0.1.0-rc.2" <that merge commit>
git push origin v0.1.0-rc.2

# 3. The release workflow runs by itself: meta, ci, staging (the stack on the runner, about 5 min)
gh run list --workflow release.yml --limit 1
gh run watch <run id>
#    green: Actions → the run → Review deployments → production → Approve
#    (publishes the GitHub pre-release; the deploy step is a no-op; deploy.yml stays off without PRODUCTION_SSH_HOST)

# 4. Deploy to AWS staging, by hand, only after step 3's staging job is green (deploy-staging doesn't check it)
#    and after "Before you start" item 3 (secrets.sh + terraform apply for #177's settings)
gh workflow run deploy-staging.yml --ref main -f action=v0.1.0-rc.2
gh run list --workflow deploy-staging.yml --limit 1
#    Actions → the run → Review deployments → staging → Approve (a staging reviewer; status waits for one too)
gh run watch <run id>                                      # ends with "staging: v0.1.0-rc.2 done"
gh workflow run deploy-staging.yml --ref main -f action=status
```

5. **Once, after this first deploy:** set the `skillforge_ai_reader` password
   ([README step 8, item 4](../../devops/aws/README.md#8-the-first-deploy)).
6. **Run the smoke checklist below.**

**If it fails:** the first run prints the OIDC subject. If AWS refuses the role, see the README's
Troubleshooting section. deploy.sh exits with 1 when it refused before changing anything, 2 when it rolled back,
and 3 when there is no healthy rollback. This is the first deploy, so the host has no previous tag: an unhealthy
rc.2 ends with **exit 3**, not a rollback, and someone must look in Session Manager. In every case, fix the cause
and tag **`v0.1.0-rc.3`**. Never move or delete rc.2.

## Release notes (draft)

Based on the 28 Dec changelog draft. Its PR list came from `changelog.py`'s own `entries()`, run over a trial
merge of `origin/main` (`e3b3083`) and `origin/DevOps` (`d90ad2b`) that was never pushed. The section that
`changelog.py update` writes lists **every PR so far**, because the changelog lists everything since the last
*final* release and there isn't one. On 28 Dec that is 127 PRs (#178 and #179 merged into DevOps that day). With
#162's own merge commit it is 128. The release PR itself is left out, as `check` allows. Don't copy a list from
here: run `update` on the real release branch and diff it against this count.

Put this block under the section's heading. It uses plain `#N`, never `([#N](`, so `changelog.py check` ignores
it. `check` compares only the set of `([#N](` links, so generated lines can also be moved between groups. #175
("Trivy: …") and #30, #31 and #66 land under "Other" because of their title prefixes. #179 ("Merge main into
DevOps: …") lands there too. Checked on the trial merge (28 Dec): after `update`, with this block in place and
#175, #30, #31 and #66 moved under AI, `check v0.1.0-rc.2 --rev HEAD` passed.

```markdown
The first release deployed to AWS staging. It lists every pull request so far, because there is no final release yet.

**Highlights since v0.1.0-rc.1** (AI → main #159, DevOps → main #162):

AI
- AI's 25 tasks are complete; AI-05 was closed without meeting its done-when (kind 86% vs 90%), prompt v3 ships
  (#138).
- Promotion gates are enforced, and skills with no baseline get a first-publish gate (`publish-gate` CLI) (#148).
  Only `candidate_eligible` allows publishing. `evidence_pending` and `publish_blocked` both block it. Backend must
  treat any other status as blocking.
- AI-16: the judge is calibrated on human labels for `review-nda`. It agreed on 80.4% (90/112, kappa 0.616), a
  narrow pass (#139). Other skills still need human labels. The metric is named "Label agreement (not all human)"
  unless every label is human (#174).
- AI-23: a live `review-nda` comparison of the baseline against the optimizer's candidate returned
  `candidate_eligible` (skill effect +14.3 points) (#155). This is **not** a real optimizer win yet: the candidate's
  direction came from the fake AI-24 priority example, and each arm ran once.
- Contract: the with-errors benchmark example counts its failed provider call in `usage.errors` (#143).
- Review fixes for #159: label provenance, merge hashes, recomputed gate rates (#171).

DevOps
- Staging on AWS (OPS-04): one t3.small in eu-north-1 runs the compose stack. Images are built on GitHub and pulled
  from ECR. Deploys run through SSM only, using OIDC with no AWS keys. Caddy serves HTTPS on port 443 only, at
  sslip.io names (#158, #163).
- Staging deploys are manual by design: Actions → deploy-staging, from `main`, with a release tag. Each run waits
  for a `staging` environment reviewer to approve it (admins can bypass). There is no deploy on merge (OPS-06).
- Release tags must be annotated, on `main`, and created by an org owner. `verify_tag.py` checks this on every
  run (#169).
- Package retention: the grace period is the presigned-link TTL plus a margin, from config (20 minutes by default,
  failing closed). Backend's retention grant runs as an idempotent deployment step (#154). Deletions verify the
  approval's run on GitHub first (#173).
- Restore: `restore.sh` replays the takedown ledger after a restore. Exit 4 means the data is restored but the
  registry must stay closed (#161). The Backend pin has the replay (#160), so the replay can run.
- Backend runs with `APP_ENV=production` on staging, with Backend's production checks: an https `PUBLIC_BASE_URL`
  and two separate login secrets. `smoke.sh` signs in, because Backend keeps projects to their owner (#177).
- Monitoring: the `APIErrorRateHigh` alert and an API row on the Services dashboard. The integration check now
  checks 401 without a login, and 404 for another user's project (#178).

Known limits
- This is an **API-checked** release. The web app at Frontend `4259274` doesn't sign users up or in yet, and its
  new-skill, questions, result and install pages are previews that don't call the API. Browser sign-up, skill
  creation, questions and download come in rc.3, after the Frontend wiring (FE-05/06/07/08/10).
- Staging is public and anyone can sign up, so the LLM stays in fake mode: no real model calls.
- Refusals and clarifying questions appear only with the real LLM. In fake mode every design run completes with
  the canned example. Only empty requests and requests over 4000 characters are still rejected.
- Retention integration (#157) is not in this release. It follows Backend #156.
- Trivy ignores CVE-2026-120506 (orjson, no fixed release yet) until 2027-01-15 (#175, #176).
- Built from Backend `ff14b2e6c79ad5001b790baf61d65ab07093fceb` and Frontend
  `42592741beecb546f6393c5966d5c9218eb077f0` (devops/release/sources.env).
```

**Built-from sources** (for the release PR body). `backend/` and `frontend/` come from `sources.env`, not from
main:

| Folder | rc.1 built from | rc.2 pin | Between the two |
|---|---|---|---|
| backend/ | `b1826fe` (BE-05, #63) | `ff14b2e` (BE-14 #172, 21 Dec) | Backend #73, #83, #90, #91, #92, #101, #102, #104, #105, #106, #109, #110, #117, #122, #123, #125, #126, #145, #146, #156, #160, #167, #172 |
| frontend/ | `30d4f7a` | `4259274` (6 Dec, "route API through same-origin proxy") | `6e9f27c` (SSE progress events), `4aa0913` (Design Run API client and types), `06bb38b` (docs), `4259274` (same-origin /api) |

## Post-deploy smoke checklist (staging)

Run these from a machine **outside AWS**, such as a laptop, unless a step says otherwise. Write down the time and
the results in the release PR or the status issue.

**Deploy state**
- [ ] `deploy-staging` with action `status` shows `current` = `v0.1.0-rc.2` and a `history.tsv` line with result
      `deployed` and `running=v0.1.0-rc.2`.
- [ ] On the host (Session Manager, `sudo -iu skillforge`), every SkillForge container runs `:0.1.0-rc.2`:
      `docker ps --format '{{.Names}} {{.Image}} {{.Status}}'` shows them up and healthy.

**TLS**
- [ ] Both names have a valid certificate, and the issuer is Let's Encrypt or ZeroSSL:
      ```bash
      for h in 56-228-58-27.sslip.io files-56-228-58-27.sslip.io; do
        echo | openssl s_client -connect 56.228.58.27:443 -servername "$h" -verify_return_error 2>/dev/null \
          | openssl x509 -noout -subject -issuer -enddate -ext subjectAltName
      done
      ```
      Each name must appear in its own SAN. `notAfter` should be about 90 days away (Let's Encrypt) or up to 90 days
      (ZeroSSL).
- [ ] `curl -sS -o /dev/null -w '%{http_code}\n' https://56-228-58-27.sslip.io/` prints `200` (no `-k`: the
      certificate must verify).

**The product, through the API** (rc.2 is an API-checked release)

These run on the host, in Session Manager as `skillforge`, from the release's own checkout. Both scripts use only
`docker compose exec/logs/port/ps` against the running stack, and neither restarts anything (no `--kill`).
```bash
sudo -iu skillforge
cd ~/skillforge/releases/v0.1.0-rc.2
```
- [ ] **`smoke.sh` passes** on the deployed stack. The release workflow ran it on the runner, and this run is on the
      host. It signs in as its own `smoke-…@example.com` account, makes one project and deletes it. The account
      stays.
      ```bash
      SKILLFORGE_IMAGE_TAG=0.1.0-rc.2 bash devops/release/smoke.sh
      ```
- [ ] **`integration-check.sh` passes, steps 0-4**, with deploy.sh's own compose command (`dc()` in deploy.sh) and
      the variables deploy.sh exports for it (`use_release`). Without them, compose can't resolve the release's
      build paths and image tag on the host.
      ```bash
      export DEPLOY_ROOT="$PWD" SKILLFORGE_IMAGE_TAG=0.1.0-rc.2
      if [ -f backend/app/main.py ]; then SKILLFORGE_BACKEND_SRC=./backend; else SKILLFORGE_BACKEND_SRC=./.demo/src/backend; fi
      if [ -f frontend/package.json ]; then DEPLOY_FRONTEND_CONTEXT=./frontend; else DEPLOY_FRONTEND_CONTEXT=./.demo/src/frontend; fi
      export SKILLFORGE_BACKEND_SRC DEPLOY_FRONTEND_CONTEXT
      DC="docker compose --project-name skillforge --project-directory $PWD --env-file $HOME/skillforge/production.env \
        -f compose.yaml -f devops/deploy/compose.production.yaml -f devops/monitoring/compose.monitoring.yaml \
        --profile production" bash devops/compose/integration-check.sh
      ```
      - Step 0 refuses unless the worker logs `LLM mode FAKE`.
      - Step 1 must print **`no login: 401`** and **`another account: 404`** (projects keep to their owner).
      - Steps 2-3: a design run and a compile run complete.
      - Step 4: an admin's presigned link, signed for `https://files-56-228-58-27.sslip.io`, downloads the package
        with its recorded sha256, and a changed link is refused.

      It leaves its own account, projects, runs and package on staging. Run on the AWS host on 29 Dec 2026, with
      these exports: exit 0. Without them it failed. #177 and #178 ran it against a local `deploy.sh`-style stack.
- [ ] **The ZIP opens:** the package that step 4 downloaded passes a full archive test.
      ```bash
      python3 -c 'import sys, zipfile; z = zipfile.ZipFile(sys.argv[1]); assert z.testzip() is None; print(len(z.namelist()), "files")' .demo/check/package.zip
      ```
- [ ] From outside AWS, **no token gets 401**:
      `curl -s -o /dev/null -w '%{http_code}\n' https://56-228-58-27.sslip.io/api/v1/projects` prints `401`.
- [ ] From outside AWS, the files host allows nothing but signed links:
      `curl -s -o /dev/null -w '%{http_code}\n' https://files-56-228-58-27.sslip.io/` prints `404`;
      the same with `-X PUT …/skillforge-packages/x` prints `404`. Step 4 prints the link as `<url>?<signature>`.
      That `<url>`, without its query, does **not** print `200`.

**In a browser: rc.3, after Frontend wiring (FE-05/06/07/08/10)**

Not part of rc.2. At Frontend `4259274` the sign-up and sign-in form, the new-skill page and the questions page
don't call the API (checked in the code, 28 Dec), so these can't pass yet. Keep them for rc.3:
- [ ] rc.3: **Sign up** with a new account (for example `staging-smoke-<date>@example.org`), then sign out and sign
      in again.
- [ ] rc.3: **Create a skill:** start a design run from the web app and wait until it finishes.
- [ ] rc.3: **Questions:** the questions page loads and the run goes on to its result. In fake mode the run never
      asks a question (see below). Answering real questions needs the real LLM, which public staging doesn't run.
- [ ] rc.3: **Download from the UI:** compile the result and download the package. The link starts with
      `https://files-56-228-58-27.sslip.io/skillforge-packages/`, and `unzip -t` passes.

**Fake mode: what the checks can't show.** Staging runs `SKILLFORGE_PIPELINE=fake`, and Backend then uses AI's
`FakePipeline` with nothing scripted. Every analyze, clarify and design step returns `ok`, with the canned
example. **Refusals ("we can't create this skill") and clarifying questions appear only with the real LLM.** In
fake mode a design run always completes. The only exception is input the real rules also reject: an empty request,
or one over 4000 characters (`failed`, `invalid_request`). A hand-written spec (`use_existing` or an edited spec)
answers 503 "Manual spec screening unavailable in fake mode". A green rc.2 says nothing about the real model's
answers.

**Nothing else is reachable from outside**
- [ ] Only 443 is open:
      ```bash
      nmap -Pn -p 22,80,443,3000,5432,6379,8000,8333,9000 56.228.58.27   # expect: 443 open, every other port filtered
      # without nmap:
      for p in 80 5432 6379 9000 8000; do
        timeout 5 bash -c "</dev/tcp/56.228.58.27/$p" 2>/dev/null && echo "$p OPEN (FAIL)" || echo "$p closed"
      done
      ```
      Required closed: **80, 5432, 6379, 9000, 8000**. 22, 3000 and 8333 should be closed too (there is no SSH; the
      host is reached through SSM only).
- [ ] `curl -m 5 http://56-228-58-27.sslip.io/` times out (port 80 is never opened).
- [ ] The inside view agrees. On the host, `sudo ss -tlnp` shows Caddy on `*:443` and every compose port (3000,
      5432, 6379, 8000, 9000, …) on `127.0.0.1`. Only sshd may also listen on `*:22`, if the image runs it; the
      security group blocks that port.

**After**
- [ ] `free -m` and `docker stats --no-stream` on the host: note the memory. Constant swapping means 2 GiB is too
      small (README, "Which instance").
- [ ] When every rc.2 item passes, rc.2 is done. Write it down in the status issue. `v0.1.0` waits for rc.3 and
      its browser checks (release.md step 7: a new changelog PR, then tag its merge commit). If an rc.2 item
      fails, fix it and tag `v0.1.0-rc.3`, which then also carries the browser checks.

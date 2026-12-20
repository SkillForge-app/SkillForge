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
  (release.md): the next rc is **`v0.1.0-rc.2`**. `v0.1.0` comes once rc.2 passes on staging, through its own changelog PR
  (release.md step 7).
- **Tag the `Release v0.1.0-rc.2` merge commit on `main`.** That commit will contain #159, #162 and OPS-07, and
  `deploy-staging` runs only from `main` (AWS trusts only `main`).

## Before you start

1. **#159 (AI → main) and #162 (DevOps → main) are merged**, each with a merge commit, and CI on `main` is green.
   #162 now also includes #163 (security group descriptions). The DevOps freeze ends when #162 lands.
2. **Staging is applied and the host has been checked:** `terraform apply` succeeded after #163, and
   [README step 7](../../devops/aws/README.md#7-check-the-host) passes. Before the first deploy,
   `https://56-228-58-27.sslip.io` should answer 502 with a valid certificate.
3. **Decide the source pins with Backend and Frontend.** `devops/release/sources.env` still pins Backend
   `6401120` and Frontend `4259274`, which are the OPS-03 pins. The smoke checklist below needs a frontend whose UI
   handles sign-up, design, compile and download against that backend. #94's re-pin to Backend `909d60a` is on hold
   until someone confirms the Frontend login works. Pick commits that build and pass their department's CI. Neither
   pinned Backend has the takedown ledger replay (#160), so a restore still stops at #161's API-image check.

## How to cut and deploy it

```bash
# 1. Changelog PR into main, from an up-to-date main
git fetch origin
git switch -c release-v0.1.0-rc.2 origin/main
python3 devops/release/changelog.py update v0.1.0-rc.2     # writes the section (about 118 PRs: no final release yet)
#    paste the "Highlights" block below under the section's heading; keep every generated ([#N](…)) line
#    set RELEASE_BACKEND_REF / RELEASE_FRONTEND_REF in devops/release/sources.env (full 40-char SHAs)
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

# 4. Deploy to AWS staging, only after step 3's staging job is green (deploy-staging doesn't check it)
gh workflow run deploy-staging.yml --ref main -f action=v0.1.0-rc.2
gh run list --workflow deploy-staging.yml --limit 1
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

The section `changelog.py update` writes lists every PR so far: about 118 on a trial merge of main + AI +
DevOps (20 Dec), because the changelog lists everything since the last *final* release and there isn't one. Put
this block under the section's heading. It uses plain `#N`, never `([#N](`, so `changelog.py check` ignores it.
Checked on the trial merge: `check` passed with the block in place.

```markdown
The first release deployed to AWS staging. It lists every pull request so far, because there is no final release yet.

**Highlights since v0.1.0-rc.1** (AI → main #159, DevOps → main #162):

AI
- Promotion gates are enforced, and skills with no baseline get a first-publish gate (`publish-gate` CLI) (#148).
  Only `candidate_eligible` allows publishing. `evidence_pending` and `publish_blocked` both block it. Backend must
  treat any other status as blocking.
- AI-16: the judge is calibrated on human labels for `review-nda`. It agreed on 80.4% (90/112, kappa 0.616), a
  narrow pass (#139). Other skills still need human labels.
- AI-23: a live `review-nda` comparison of the baseline against the optimizer's candidate returned
  `candidate_eligible` (#155). This is **not** a real optimizer win yet: the candidate's direction came from the
  fake AI-24 priority example, and each arm ran once.
- Contract: the with-errors benchmark example counts its failed provider call in `usage.errors` (#143).

DevOps
- Staging on AWS (OPS-04): one t3.small in eu-north-1 runs the compose stack. Images are built on GitHub and pulled
  from ECR. Deploys run through SSM only, using OIDC with no AWS keys. Caddy serves HTTPS on port 443 only, at
  sslip.io names. Deploys are manual: Actions → deploy-staging (#158, #163).
- Package retention: the grace period is the presigned-link TTL plus a margin, from config (20 minutes by default,
  failing closed). Backend's retention grant runs as an idempotent deployment step (#154).
- Restore: `restore.sh` replays the takedown ledger after a restore. Exit 4 means the data is restored but the
  registry must stay closed (#161).

Known limits
- Staging is public and anyone can sign up, so the LLM stays in fake mode: no real model calls.
- The ledger replay stops at its API-image check until a Backend with #160 is pinned.
- Retention integration (#157) is not in this release. It follows Backend #156.
- Built from Backend `<sha>` and Frontend `<sha>` (devops/release/sources.env).
```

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

**The product, in a browser at `https://56-228-58-27.sslip.io`**
- [ ] **Sign up** with a new account (for example `staging-smoke-<date>@example.org`), then sign out and sign in again.
- [ ] **Design:** start a design run and wait until it finishes. The LLM runs in fake mode, so the answer is canned.
- [ ] **Compile** the result into a package.
- [ ] **Download** the package. The link must start with
      `https://files-56-228-58-27.sslip.io/skillforge-packages/`, the file must download, and `unzip -t` (or the
      archive's own check) must pass. This is the check that `S3_PUBLIC_ENDPOINT` and the files host work.
- [ ] The files host allows nothing else:
      `curl -s -o /dev/null -w '%{http_code}\n' https://files-56-228-58-27.sslip.io/` prints `404`;
      the same with `-X PUT …/skillforge-packages/x` prints `404`; the download URL without its `?X-Amz-…` query
      does **not** print `200`.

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
- [ ] When every item passes, cut `v0.1.0` (release.md step 7: a new changelog PR, then tag its merge commit). If
      any item fails, fix it and tag `v0.1.0-rc.3`.

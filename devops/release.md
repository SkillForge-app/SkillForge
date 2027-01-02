# Release process (OPS-15)

How SkillForge is versioned, how a release is built, checked and approved, and how to cut one.

**In short:** merge a changelog PR, push an annotated tag `vX.Y.Z` (or `vX.Y.Z-rc.N`), and the release workflow
does the rest:

```
tag push ─► meta ─► ci ─► staging ─► production
            trust    the full   the whole stack,   waits for approval
            the tag, CI         built with the     (environment `production`),
            changelog           version's images,  then "deploys" (a no-op until OPS-16)
                                health + smoke     and publishes the GitHub Release
```

## Versions and tags

- **SemVer tags:** `vMAJOR.MINOR.PATCH`, for example `v0.1.0`. Pre-releases are `vMAJOR.MINOR.PATCH-rc.N`, for
  example `v0.1.0-rc.1`. No other form is accepted: no leading zeros, no `-beta`, no build suffix. The workflow
  rejects any other `v*` tag.
- **While the version is 0.x** (before the production launch, P4): MINOR for new features, PATCH for fixes only.
  `v1.0.0` is the production launch.
- **Release candidates come first.** Tag `vX.Y.Z-rc.1`, let it pass staging, then tag `vX.Y.Z` on the **same
  commit** once you're happy. A fix means a new commit and the next rc (`-rc.2`).
- **Tags are annotated** (`git tag -a`), and they are **never moved or deleted**: the `release-tags-immutable`
  ruleset enforces it (see "Release tags and the `production` rule" below). A bad release is followed by a new one,
  never repaired in place: other people may already have fetched the tag.
- **Every release comes from `main`, pre-releases too.** The workflow checks that the tagged commit is reachable from
  `main` before anything from the tag runs ([Tag trust](#tag-trust)). Until 21 Dec 2026 a pre-release could come from
  any branch; that ended with the review of #162.
- **Who tags:** the DevOps lead. Only org owners can create `v*` tags (the `release-tags-create` ruleset). The
  backup approves `production` when the lead is away ([secrets.md](secrets.md#github-environments)) but asks the
  lead to tag.

## Changelog

`CHANGELOG.md`, at the repository root, has one section per tag, newest first. `devops/release/changelog.py`
writes the sections. It uses Python's standard library and `git` only, so no new tool is needed, and it works
offline.

- **Where the entries come from:** every PR merged since the previous **final** release tag. A PR's merge commit
  is `<PR title> (#N)` (the repository's merge-commit setting, `setup-org.sh`), so the script reads the titles from
  `git log` and needs no API. Merges without `(#N)`, such as `Merge branch 'main' into X`, are left out, and so are
  pull requests merged in the old repository before the move. PRs merged into a department branch count too.
- **Pre-releases are cumulative:** `v0.2.0-rc.2` lists everything since `v0.1.0`, the same as `v0.2.0` will.
- **The first release** has no previous tag, so it lists every PR in the repository's history.
- **Grouping:** by the title's prefix: `AI…` → AI, `BE…` → Backend, `DE…` → Data Engineering, `FE…` or
  `feat(frontend)` → Frontend, `OPS…` → DevOps, `chore(deps)` → Dependencies, anything else → Other.
- **The changelog is part of the release:** its section is committed **before** the tag. The workflow's first job
  checks that the tagged commit's `CHANGELOG.md` has a section for the tag that lists exactly the PRs `git` says
  were merged. The one PR it may leave out is the PR whose merge commit is the tagged commit itself, which is the
  changelog PR. The GitHub Release's notes are that section. You may reword entries; keep the `(#N)` links.

```bash
python3 devops/release/changelog.py notes  v0.2.0-rc.1   # print the section, change nothing
python3 devops/release/changelog.py update v0.2.0-rc.1   # write it into CHANGELOG.md
python3 devops/release/changelog.py check  v0.2.0-rc.1   # what the workflow runs (default: the tag, else HEAD)
python3 devops/release/changelog.py --selftest           # the script's own tests (CI runs these)
```

## The release workflow

`.github/workflows/release.yml` runs on every pushed `v*` tag. Run it again for an existing tag with **Actions →
release → Run workflow**, choosing the tag under "Use workflow from". It refuses to run on a branch.

| Job | What it does | Fails when |
|---|---|---|
| `meta` | Checks the tag is trusted with **main's** `release/verify_tag.py` ([Tag trust](#tag-trust)); reads the version from the tag; checks the pinned sources (`release/sources.sh`) and runs `changelog.py check` | The tag isn't annotated, isn't on `main`, has a signature GitHub doesn't verify, or no active ruleset restricts creating it to org owners (or `RULESET_READ_TOKEN` is missing); the tag isn't `vX.Y.Z` / `vX.Y.Z-rc.N`; a source isn't pinned to a full SHA; or the changelog is missing or stale |
| `ci` | The whole CI (`ci.yml`, called as a reusable workflow) on the tagged commit: every department's tests, `repo-checks` and `secret-scan` | Any CI job fails |
| `staging` | Environment `staging`. Starts the **full stack** on the runner with `devops/demo/demo.sh` in fake LLM mode: postgres, redis, migrate, api, model-init, worker and web, plus the seed and health table. Images are tagged with the version (`skillforge-api:0.1.0-rc.1`, …). Then `devops/release/smoke.sh` runs | A service isn't healthy, an image doesn't carry the version, or the smoke test fails |
| `production` | Environment `production`: **waits for a reviewer's approval** in the GitHub UI. Then the deploy step, a documented no-op until OPS-16, and the **GitHub Release** with the changelog section as notes (marked pre-release for an rc) | The approval is rejected, or the release can't be published |

The workflow's one secret is `RULESET_READ_TOKEN` (read-only, [Tag trust](#tag-trust)), given to `meta`'s trust step
only. The LLM runs in fake mode, so a release never spends money, and `GITHUB_TOKEN` can write only in the
`production` job, after the approval, to publish the GitHub Release.

### Staging is the stack on the runner

There is no cloud host, so `staging` is the same stack the Codespaces demo runs, started on the GitHub runner and
thrown away at the end. It is checked in two ways:

- **Health:** `demo.sh` waits for every health check, runs the seed, and fails unless its health table is all up.
- **Smoke test** (`devops/release/smoke.sh`):
  - the API answers `/health`;
  - it signs in as its own account (`devops/demo/seed.py token` in the api container, as the integration check
    does: Backend keeps projects to their owner), then a project goes through a full round trip on the API (create,
    read, delete, then a 404). At exit it deletes its account with `DELETE /auth/me` (Backend #223); a Backend
    from before #223 answers 405 and the account stays, owning nothing. Any other answer fails the test;
  - the web app serves its page and its static assets;
  - the web app asks not to be indexed (P0-8): the page has a `noindex` robots meta tag and `/robots.txt` has
    `Disallow: /`. The image is built for staging's origin (`NEXT_PUBLIC_SITE_URL`) and never with
    `NEXT_PUBLIC_INDEXABLE=true`. A release that pins a Frontend from before P0-8 fails here;
  - every SkillForge container runs the image tagged with the version under test. `migrate`'s exited container is
    checked when it is there: `demo.sh` leaves it, `devops/deploy/deploy.sh` runs it with `run --rm` and leaves none.

You can run it locally after `demo.sh`: `SKILLFORGE_IMAGE_TAG=local bash devops/release/smoke.sh`.

**What it is not:** a long-lived environment with real data. No data survives the run, and there are no live
model calls.

### Production: the gate is real, the deploy is not (yet)

The `production` job waits until a required reviewer approves it in the GitHub UI: **Actions → the run → Review
deployments → production → Approve or Reject**. The reviewers are listed in
[secrets.md](secrets.md#github-environments). A rejection stops the release: no deploy and no GitHub Release.

Until OPS-16 brings a host, the deploy step only prints what it would deploy. The images are built and checked in
`staging`, but they are not pushed anywhere, because nothing would pull them yet. OPS-16 adds both: pushing the
version's images to a registry, and the deploy itself, in this same job, behind the same gate.

**Deploying to a Compose host (OPS-07):** the separate `deploy` workflow deploys the same tag to one Docker
Compose host over SSH, behind its own `production` approval, once its `staging` job has passed here. The host
builds the images itself and rolls back by itself when the new release isn't healthy. It is off until the
repository secret `PRODUCTION_SSH_HOST` exists: [deploy/README.md](deploy/README.md).

### Where the images come from

`compose.yaml` names the images `skillforge-<name>:${SKILLFORGE_IMAGE_TAG:-local}`. The workflow sets
`SKILLFORGE_IMAGE_TAG` to the version, and local work keeps `:local`.

`backend/` and `frontend/` are not on `main` yet, so the demo exports them from their department branches
(`devops/demo/fetch-sources.sh`). A branch head moves, and can be broken: on 5 Dec 2026 the `Frontend` head
(`6e9f27c`) imported a file that was never committed, so its web build failed. So a release **pins** them:
`devops/release/sources.env` holds the full commit SHA of each, committed in the changelog PR, and the tag then
fixes every source. `meta` checks the file, and `staging` builds exactly those commits
(`devops/release/sources.sh`). The commits are also recorded in the `staging` summary and the GitHub Release notes.
Once a folder is on `main`, it comes from the tag itself and its line is ignored.

## How to cut a release

1. **Pick the version** (above), for example `v0.2.0-rc.1`.
2. **Changelog PR:** from an up-to-date branch,
   `python3 devops/release/changelog.py update v0.2.0-rc.1`, review `CHANGELOG.md`, and set the backend and
   frontend commits in `devops/release/sources.env`. Pick commits that build and pass their department's CI, and
   ask Backend and Frontend which ones. Open a PR titled `Release v0.2.0-rc.1` and merge it with a merge commit.
   If other PRs were merged while it was open, run `update` again first: `meta` would fail otherwise.
3. **Tag the merge commit and push the tag:**
   ```bash
   git fetch origin
   git tag -a v0.2.0-rc.1 -m "v0.2.0-rc.1" <merge commit>
   git push origin v0.2.0-rc.1
   ```
4. **Watch the run** (Actions → release). `meta`, `ci` and `staging` run on their own, in about 5 minutes (v0.1.0-rc.1: 3 minutes 30 seconds).
5. **Approve production** when `staging` is green and nothing else is going on: Review deployments → production →
   Approve. Reject if anything looks wrong.
6. **Check** the GitHub Release (Releases page): its notes and its pre-release flag.
7. **Final release:** when the rc is good, `update vX.Y.Z` in a new changelog PR, then tag its merge commit.

### When something fails

- **`meta` fails:** the message says why: the tag's trust (not annotated, not on `main`, a bad signature, the
  ruleset, the token), the tag's form, or the changelog. Never move the tag. Fix the cause, then tag the next rc (or the next patch).
- **`ci` or `staging` fails:** read the job log (the `staging` job prints the stack's logs on failure). For a
  flaky step, use **Re-run failed jobs**. Otherwise fix it and tag the next rc.
- **Rejected at `production`:** nothing was deployed or published. Tag the next rc after the fix.
- **A published release is wrong:** publish a new one. Never delete or edit a tag or release without the DevOps
  lead's OK.

## How OPS-15's "done when" is met

**Done when: rehearsed end to end on staging.** Rehearsed on 5 Dec 2026 with the pre-release tag **`v0.1.0-rc.1`**
(annotated, on commit `0115aef` of the `OPS-15-release` branch). One run, from the tag push to the published
release, took 6 minutes 35 seconds:
[release run 47555744780](https://github.com/SkillForge-app/SkillForge/actions/runs/47555744780).

| Step | Result | Evidence |
|---|---|---|
| `meta` | Passed: the tag form is valid; it is an rc, so no `main` check; both sources are pinned; `CHANGELOG.md` matches git (33 PRs, #1–#70) | [job](https://github.com/SkillForge-app/SkillForge/actions/runs/47555744780/job/145785445725) |
| `ci` | Passed: the whole CI on the tag, every department's workflow included (`ai`, `backend`, `frontend`, `data`), plus `repo-checks` and `secret-scan` | [`ci-ok`](https://github.com/SkillForge-app/SkillForge/actions/runs/47555744780/job/145786055146) |
| `staging` | Passed: `skillforge-api`, `-worker` and `-web` were built as `:0.1.0-rc.1` from Backend `b1826fe` and Frontend `30d4f7a`. Every row of the health table was up (postgres, redis, migrate at `be05_request_analysis`, api, seed, worker, web). The smoke test passed: every container ran the `0.1.0-rc.1` images, a project went through create, read, delete and 404, and the web app served its assets | [job](https://github.com/SkillForge-app/SkillForge/actions/runs/47555744780/job/145786094544); deployment 8314072733 |
| `production` approval | The job waited until `zaid2658a-debug` approved it in the GitHub UI | [job](https://github.com/SkillForge-app/SkillForge/actions/runs/47555744780/job/145786564884); deployment 8314091310 |
| `production` deploy | The no-op step ran (no host until OPS-16) | same job |
| GitHub Release | Published by the workflow as a **pre-release**, with the changelog section and the built-from commits as notes | [v0.1.0-rc.1](https://github.com/SkillForge-app/SkillForge/releases/tag/v0.1.0-rc.1) |

Before that run, the same `staging` steps were rehearsed on a laptop, in a separate compose project. The first
try found that the `Frontend` head (`6e9f27c`) doesn't build, which is why releases now pin their sources. With the
pins, the stack and the smoke test passed, and the smoke test failed as it should when given the wrong image tag.

## Release tags and the `production` rule

A run started by a tag runs on `refs/tags/v…`, which is not a branch. `production` accepted deployments from the
`main` branch only (OPS-05), so GitHub would have refused the `production` job before even asking for approval. On
5 Dec 2026 the DevOps lead chose to allow release tags, and to protect the tags instead. All of this is in
`devops/github/setup-org.sh`:

| Setting | What it does |
|---|---|
| `production` deployment refs: the branch `main` and the tag pattern `v*` | A release tag's run can reach the approval. A required reviewer still has to approve every deployment |
| Ruleset `release-tags-create` (`ruleset-release-tags-create.json`) | Only org owners can create a `v*` tag |
| Ruleset `release-tags-immutable` (`ruleset-release-tags-immutable.json`) | Nobody, owners included, can move or delete a `v*` tag. To remove one anyway, the lead disables this ruleset on purpose, then enables it again |
| `meta` in `release.yml` | Every tag must pass [Tag trust](#tag-trust) before anything from it runs |

When OPS-16 makes `production` a real deployment, decide whether pre-releases should still deploy there or stop at
`staging`.

## Tag trust

A tag push runs whatever the tag points at. Before anything from a tag runs, `release.yml` (`meta`) and
`deploy-staging.yml` (`gate`) run `devops/release/verify_tag.py`, always **main's** copy: `deploy-staging` runs from
`main`, and `release.yml` takes the file from `origin/main`, never from the tag. It fetches the tag and `main` from
GitHub itself, into a throwaway repository, and stops the run at the first check that fails:

| Check | Why |
|---|---|
| The tag is **annotated**, named as its ref, and points straight at a commit | Releases are annotated (`git tag -a`). A lightweight tag is a bare ref, with no tagger and nothing to sign |
| Its commit is **reachable from `main`** | Everything released went through `main`'s pull request review, code owners and CI |
| If it is **signed** (PGP, SSH or X.509), GitHub says the signature is **verified** | A signature that doesn't verify is worse than none. An unsigned tag passes (below) |
| An **active tag ruleset** covers `refs/tags/<tag>`, has the `creation` rule, and lets **only organization owners** bypass it (`release-tags-create`) | Then only an org owner can have created the tag. Read through the API on every run, so a ruleset switched off or widened stops releases instead of being trusted from memory |

`deploy` (OPS-07) is covered too: it deploys a tag only after the release workflow's `staging` job of that tag
passed, and `staging` needs `meta`. `deploy-staging`'s `staging` job also checks that the tag it builds is the very
tag object `gate` verified.

**`RULESET_READ_TOKEN`:** GitHub shows a ruleset's bypass list only to a token that can administer the repository; the
workflow's own `GITHUB_TOKEN` sees the ruleset without it. So the ruleset check needs a repository secret
`RULESET_READ_TOKEN`: a fine-grained personal access token of an org owner, resource owner `SkillForge-app`, only the
`SkillForge` repository, **Repository permissions → Administration: Read-only** and nothing else (Metadata: read-only
comes with it), expiring within a year. Without it, or with a token that can't see the bypass list, every release
and every staging deploy of a tag stops in `meta` / `gate` and says why. Never assumed. Rotate it before it expires:

```bash
gh secret set RULESET_READ_TOKEN --repo SkillForge-app/SkillForge   # paste the token; it is never echoed
```

**Why signing is not required yet:** on 21 Dec 2026 the only org owner (the DevOps lead) had no GPG or SSH signing
key registered on GitHub, and `v0.1.0-rc.1` is unsigned. Requiring signatures today would stop every release.
GitHub's rulesets can't require a signed tag object either (their signature rule is about commits), so the requirement
would live only in `verify_tag.py`. Until then, who can create a `v*` tag is limited by `release-tags-create` (checked
on every run) and nobody can move one (`release-tags-immutable`). What signing would add is protection against a
stolen owner session or token: whoever pushes a tag would also need the owner's key. To require it: every owner who
tags registers a signing key on GitHub and signs with `git tag -s`, then a PR to `main` makes an unsigned tag fail in
`verify_tag.py` (`signature()`).

**Limits:** a tag's own `release.yml` is what GitHub runs for that tag. Main's checks protect tags on commits whose
`release.yml` already has the trust step, which is every commit on `main` after this change reached it. Until it does,
`meta` fails for every tag ("main has no devops/release/verify_tag.py yet"). `deploy-staging` has no such gap: it runs
from `main`.

```bash
python3 -m unittest discover -s devops/release -p 'test_*.py'   # the checks' tests (CI runs these)
```

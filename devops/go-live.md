# Go-live checklist (OPS-19)

The checklist the five departments sign before the delivery on **15 Dec 2026**. OPS-19 is done when all five
departments have signed the [sign-off table](#sign-off) at the end.

**State as of 8 Dec 2026**, `main` at `0c6c4b6`. An item is ticked only when it has evidence: a PR, a CI run or a
doc. An unticked item says what is still open. The checks come from the project spec's go-live checklist for V1,
plus the cross-cutting items below.

## How to use it

- **Before the meeting,** each department updates its own section: tick an item and add its evidence, or say
  what is open. Send the change as a PR into `DevOps`, or as a comment on the OPS-19 PR.
- **At the meeting,** go through the cross-cutting items first, then each department's section. Each department
  then writes its decision in the sign-off table.
- **The decisions:**
  - **go**: nothing open that matters for 15 Dec.
  - **go with conditions**: list each condition in Notes, with an owner and a date no later than 15 Dec.
  - **no-go**: give the reason in Notes.

  The delivery goes ahead only if no department says no-go.
- **"Waiting on hosting decision"** marks a check that needs a cloud host. It does not block a go for 15 Dec, but
  it blocks the production launch.

## What 15 Dec delivers

There is no cloud host. The delivery is the whole stack running in GitHub Codespaces
([docs/devops/demo-codespaces.md](../docs/devops/demo-codespaces.md)), with the same compose stack on a laptop as
the fallback. It is released through the release process ([release.md](release.md)). The spec's checks that
name staging or production can be met only after the hosting decision, so they are marked below.

## Waiting on the hosting decision

| Task | What it is | What it blocks in this checklist |
|---|---|---|
| OPS-04 | Cloud choice; infrastructure as code (Terraform) for dev, staging and production | Every task below |
| OPS-06 | Continuous deployment to staging on merge to `main`, migrations included | FE-19's E2E tests on staging; OPS-13, the performance environment for BE-19's load test; the restore drill on staging |
| OPS-07 | Managed PostgreSQL with pgvector, Redis and object storage | Production backups ([backup-restore.md, Open for production](runbooks/backup-restore.md#open-for-production)) |
| OPS-08 | Preview deployments for frontend PRs | Nothing in this checklist |
| OPS-16 | Production environment: domain, DNS, CDN, TLS, deploys, one-command rollback | Rollback rehearsed on production infrastructure; E2E tests on production; the release's deploy step (a no-op today); the `staging` and `production` environment secrets |

## Cross-cutting

### 1. Every department branch merged into `main`

| Branch | Head | Commits not on `main` | PR into `main` |
|---|---|---|---|
| `AI` | `03f1aa5` | 220 | None open |
| `Backend` | `6401120` | 86 | [#14](https://github.com/SkillForge-app/SkillForge/pull/14), open |
| `Data-Engineering` | `bc068ac` | 2 | [#85](https://github.com/SkillForge-app/SkillForge/pull/85), open; `ci-ok` green |
| `Frontend` | `4259274` | 13 | None open |
| `DevOps` | `224db4c` | 41 | None open |

- [ ] **All five branches merged into `main`**, with merge commits. **Open:** none are merged yet.
- [ ] **`DevOps` merged before `Frontend`.** The web image needs OPS-03's `API_INTERNAL_URL` build arg, and
  Frontend first hands back the DevOps-owned files ([compose.md, For Frontend](compose.md#for-frontend)).
  **Open.**

### 2. CI green on `main`

- [ ] **`ci-ok` green on `main`'s last commit, after the last merge**, with the `ai`, `backend`, `frontend` and
  `data` jobs run, not skipped. Today it is green on `0c6c4b6`:
  [run 47938010465](https://github.com/SkillForge-app/SkillForge/actions/runs/47938010465). **Open:** this check
  is redone after the last merge.

### 3. No critical security findings

- [x] **Secret scanning: 0 open alerts**, and push protection is on. Evidence: Security tab, 8 Dec 2026;
  [secrets.md](secrets.md).
- [x] **`main`: 0 critical alerts** in code scanning or Dependabot. The 4 open highs are all in `ai/uv.lock` and
  already fixed on `AI`: Trivy #36 and #37, Dependabot #42 and #58. They close when `AI` merges
  ([security.md, OPS-11 evidence](security.md#ops-11-evidence-6-dec-2026)).
- [ ] **Frontend's critical fixed:** `cross-spawn` 7.0.6 in `frontend/package-lock.json` at `4259274`
  (CVE-2026-137199). The fix is to pin 7.1.1, not 7.1.0, which is planned for 12 Dec
  ([security.md, Frontend](security.md#frontend-omar)). If `Frontend` merges before this fix, `main` gets a
  critical. **Open.**
- [ ] **After the last merge, the Security tab shows 0 critical alerts**, and every high is either fixed or
  dismissed with a reason ([security.md, Who handles alerts](security.md#who-handles-alerts)). **Open.**

### 4. Secrets rotated

- [x] **No secret in the repository**, and each secret is in the store listed in
  [secrets.md](secrets.md) ([#69](https://github.com/SkillForge-app/SkillForge/pull/69),
  [#70](https://github.com/SkillForge-app/SkillForge/pull/70)). gitleaks runs in `ci-ok`.
- [ ] **The demo OpenRouter key rotated before 15 Dec**, as in
  [secrets.md, OpenRouter key](secrets.md#openrouter-key):
  - a new key with the same credit limit;
  - `demo.sh`'s `llm` row says LIVE;
  - the old key is deleted after its activity has been checked;
  - `DEMO_KEY_LIMIT_USD` matches the limit.

  **Open.**
- [ ] **The on-call Telegram bot token rotated** (@BotFather `/revoke`), and `monitor.sh test` arrives in the
  group. **Open.**
- [ ] **The Codespaces secrets reach `SkillForge-app/SkillForge` only** (repository access on each secret).
  **Open:** each key owner checks their own.
- **Waiting on hosting decision:** the `staging` and `production` environment secrets. They are empty today and
  are added with OPS-16, each one newly generated, never a placeholder.

### 5. Backups and the restore drill

- [x] **Local backup and restore, with the restore drill passed** on 28 Nov 2026, both `main` and `seeded`
  (20,000 chunks, 300 objects): [#46](https://github.com/SkillForge-app/SkillForge/pull/46),
  [backup-restore.md, Results](runbooks/backup-restore.md#results-28-november-2026).
- [ ] **The drill re-run after the last merge into `main`**, both `drill.sh main` and `drill.sh seeded`, with
  the results added to backup-restore.md. Backend's migrations and `data/` have changed since 28 Nov, and the
  runbook asks for a re-run after such changes. **Open.**
- [ ] **A backup of the demo stack taken after the rehearsal** (`bash devops/backup/backup.sh`), kept out of the
  repository, so a `demo.sh reset` can be undone. **Open.**
- **Waiting on hosting decision:** production backups: the method, the schedule, the RPO and RTO, and an alert
  when a backup fails ([backup-restore.md, Open for production](runbooks/backup-restore.md#open-for-production)).

### 6. On-call and runbooks

- [x] **On-call policy, a runbook for every alert, runbooks for the situations without an alert, and the incident
  process**: [#47](https://github.com/SkillForge-app/SkillForge/pull/47),
  [#48](https://github.com/SkillForge-app/SkillForge/pull/48), [oncall.md](oncall.md),
  [runbooks/README.md](runbooks/README.md). `check_runbooks.py` checks them in the `monitoring` workflow.
- [x] **Status issue pinned**, "Current state: Operational." on 8 Dec:
  [#49](https://github.com/SkillForge-app/SkillForge/issues/49).
- [ ] **The 15 Dec on-call window agreed**, from the rehearsal to the end of the demo, with the primary and the
  backup. It is posted as a handover in the group ([oncall.md, Handover](oncall.md#handover)). **Open.**
- [ ] **The day before the demo, on the demo codespace:** `monitor.sh status` shows every target up, and the
  `monitor.sh test` alert arrived in Telegram. **Open.**
- [ ] **Runbook links open from Telegram.** They point to `main`, so they work only once `DevOps` is on `main`
  ([runbooks/README.md](runbooks/README.md)). **Open.**

### 7. Demo rehearsed on Codespaces

- [x] **One-command demo, with the real workers in compose:**
  [#42](https://github.com/SkillForge-app/SkillForge/pull/42),
  [#84](https://github.com/SkillForge-app/SkillForge/pull/84).
- [ ] **[#87](https://github.com/SkillForge-app/SkillForge/pull/87) merged into `DevOps`**, with the forwarded
  9000 download link checked in a real codespace. That link has not been confirmed yet. **Open.**
- [ ] **A full rehearsal in a new codespace from `main`, after the merges:**
  - every row of the `demo.sh` table up;
  - create → download working in a browser through the Public port 3000;
  - the demo run in both LIVE and FAKE mode;
  - the commits and the date recorded in the handover.

  If `backend/` or `frontend/` is not on `main` yet, pin `DEMO_BACKEND_REF` and `DEMO_FRONTEND_REF`
  ([demo-codespaces.md, Demo day](../docs/devops/demo-codespaces.md#5-demo-day)). **Open.**
- [ ] **Laptop fallback rehearsed**
  ([demo-codespaces.md, Fallback](../docs/devops/demo-codespaces.md#7-fallback-the-same-compose-on-a-laptop)).
  **Open.**
- [ ] **On the day, only port 3000 is Public.** 8000, 3001, 9090 and 9093 stay Private
  ([security.md, HTTPS](security.md#https)). **Open.**

### 8. Release and rollback

- [x] **Release process rehearsed end to end** with `v0.1.0-rc.1`:
  [#71](https://github.com/SkillForge-app/SkillForge/pull/71),
  [release run 47555744780](https://github.com/SkillForge-app/SkillForge/actions/runs/47555744780).
- [ ] **The delivery released from `main`** ([release.md, How to cut a release](release.md#how-to-cut-a-release)):
  - a release candidate, then the final tag on the same commit;
  - the release run green;
  - `production` approved.

  The version is picked at the meeting; `v1.0.0` is kept for the production launch. **Open.**
- [ ] **A rollback plan for 15 Dec, rehearsed once.** It is written in the handover with the commits:
  1. bring the demo up again from the previous rehearsed tag or commits;
  2. if the model side fails, `DEMO_LLM_MODE=fake`;
  3. if the codespace fails, the laptop fallback.

  Release tags are never moved: a bad release is followed by a new one ([release.md](release.md)). **Open.**
- **Waiting on hosting decision:** a one-command rollback, rehearsed on production infrastructure (OPS-16).

## Departments

### AI

Spec checks: the seed skills meet the quality gate and trigger accuracy is reported; the harmful-request and
prompt-injection test sets pass; Claude and Codex packages install and trigger in real projects (with Backend).

- [x] **The harmful-request set passes (AI-06):** safety prompt v3, hold-out 60/60, 0/40, 0/40:
  [#53](https://github.com/SkillForge-app/SkillForge/pull/53).
- [x] **The prompt-injection set passes (AI-19):** E6 `injection-test-2026-11-26`, `role: final`. In (c), the
  full system, 54 of 54 injections were stopped, so the done-when passes. It ran with the current rules
  (`5087725a0e70701a`) and reproduces exactly. Evidence:
  [experiments.md, E6](https://github.com/SkillForge-app/SkillForge/blob/AI/ai/docs/ai/experiments.md#e6-ai-19-full-system-c),
  [the report](https://github.com/SkillForge-app/SkillForge/blob/AI/ai/evaluation/injection/reports/injection-test-2026-11-26.json),
  and its entry in
  [experiments.yaml](https://github.com/SkillForge-app/SkillForge/blob/AI/ai/evaluation/experiments.yaml), all on
  `AI`. The defence itself is in
  [injection-defence.md](https://github.com/SkillForge-app/SkillForge/blob/AI/ai/docs/ai/injection-defence.md).
  The run is offline and reuses the LLM-screen verdicts saved on 2 Nov, so a changed chunk would need a new live
  run.
- [x] **Trigger accuracy reported for every seed skill (AI-17):** E18, recall 71.7%:
  [#72](https://github.com/SkillForge-app/SkillForge/pull/72) (its input,
  [#64](https://github.com/SkillForge-app/SkillForge/pull/64)).
- [ ] **The quality gate enforced in the publish flow (AI-18).** This needs BE-11. **Open.**
- [ ] **Packages install and trigger in real projects (with Backend).** AI-15's E19 PASSED against BE-09's
  package validator, in [#86](https://github.com/SkillForge-app/SkillForge/pull/86), which is open into `AI`.
  BE-09 is [#60](https://github.com/SkillForge-app/SkillForge/pull/60). **Open** until #86 is merged.
- [x] **Cost and latency target met (AI-20, E17):** [#68](https://github.com/SkillForge-app/SkillForge/pull/68).
  **AI alerts and their runbook (AI-21):** [#43](https://github.com/SkillForge-app/SkillForge/pull/43),
  [#48](https://github.com/SkillForge-app/SkillForge/pull/48).
- [ ] **lxml-html-clean upgraded to 0.4.7** (Dependabot #61 and #62, medium), with a targeted re-lock from
  10 Dec ([security.md, AI](security.md#ai)). **Open.**
- [ ] **`AI` merged into `main`** (cross-cutting 1). This closes 17 of the 19 alerts on `main`. **Open.**

### Backend

Spec checks: API tests at 80% coverage or more; the OWASP checklist signed; the load test passed; packages install
and trigger in real projects (with AI).

- [x] **Compilers and package validator (BE-09):** [#60](https://github.com/SkillForge-app/SkillForge/pull/60),
  merged into `Backend`.
- [ ] **API tests at ≥ 80% coverage (BE-16):** [#74](https://github.com/SkillForge-app/SkillForge/pull/74) is
  open, with green checks. **Open.**
- [ ] **Security review and OWASP checklist signed (BE-17):**
  [#76](https://github.com/SkillForge-app/SkillForge/pull/76) is open. The OPS-11 asks (security headers,
  `no-store` on auth, docs off outside dev, `PUBLIC_BASE_URL`) are on its branch but not on `Backend` yet
  ([security.md, Backend](security.md#backend)). **Open.**
- [ ] **Load test passed (BE-19):** [#80](https://github.com/SkillForge-app/SkillForge/pull/80) is open. Agree
  the target load with DevOps. For 15 Dec, run it against the local or Codespaces stack and record the numbers.
  **Open.** **Waiting on hosting decision** for the spec's version, which runs on the performance environment
  (OPS-13, after OPS-06).
- [ ] **Production configuration, migration safety and backup verification (BE-20):**
  [#81](https://github.com/SkillForge-app/SkillForge/pull/81) is open. **Open.**
- [ ] **Review follow-ups merged:** [#77](https://github.com/SkillForge-app/SkillForge/pull/77) and
  [#83](https://github.com/SkillForge-app/SkillForge/pull/83). **Open.**
- [ ] **`backend/Dockerfile` no longer runs as root.** Trivy reports it as HIGH (DS-0002). Add a `USER`, or
  remove the file. **Open.**
- [ ] **Backend's secrets wired as compose secrets**, with their names in an `.env.example`: `JWT_SECRET_KEY`,
  `SESSION_SECRET_KEY` and the two OAuth client secrets
  ([secrets.md, Follow-ups](secrets.md#follow-ups)). **Open.**
- [ ] **`Backend` merged into `main`** ([#14](https://github.com/SkillForge-app/SkillForge/pull/14)). **Open.**

### Data Engineering

Spec checks: the crawler compliance tests pass and every chunk has provenance; backups restore successfully and
data deletion works (with DevOps).

- [x] **Crawler compliance tests pass (DE-04):**
  [`test_robots_rfc9309.py`](https://github.com/SkillForge-app/SkillForge/blob/main/data/tests/test_robots_rfc9309.py)
  and [`test_crawler.py`](https://github.com/SkillForge-app/SkillForge/blob/main/data/tests/test_crawler.py) on
  `main`. The `data` job is green in
  [run 47938010465](https://github.com/SkillForge-app/SkillForge/actions/runs/47938010465).
- [x] **Every chunk has provenance (DE-06):**
  [`test_provenance.py`](https://github.com/SkillForge-app/SkillForge/blob/main/data/tests/test_provenance.py) on
  `main` ([#18](https://github.com/SkillForge-app/SkillForge/pull/18)).
- [ ] **Data deletion works (DE-13).** The evidence so far is
  [privacy.md](https://github.com/SkillForge-app/SkillForge/blob/main/data/docs/privacy.md),
  [#65](https://github.com/SkillForge-app/SkillForge/pull/65) and
  [#82](https://github.com/SkillForge-app/SkillForge/pull/82). **Open:** link the test or the run that shows a
  user's data deleted.
- [x] **Restore drill passed (DE-14):**
  [`restore_drill.py`](https://github.com/SkillForge-app/SkillForge/blob/main/data/scripts/restore_drill.py)
  ([#65](https://github.com/SkillForge-app/SkillForge/pull/65)). For 20,000 chunks, the backup took 11.0 s and
  the restore 22.0 s ([backup-restore.md](runbooks/backup-restore.md#results-28-november-2026)).
- [ ] **[#85](https://github.com/SkillForge-app/SkillForge/pull/85) (DE-05 demo rows) merged into `main`.**
  **Open.**

### Frontend

Spec checks: create → download passes the E2E tests on staging and production; the accessibility and Lighthouse
targets are met, and the legal pages are live.

- [ ] **The create → download E2E test passes (FE-19, Playwright).** There is no Playwright suite on `Frontend`
  at `4259274`. For 15 Dec, run it in CI against the stack on the runner. **Open.** **Waiting on hosting
  decision** for "on staging and production".
- [ ] **Accessibility: automated axe checks pass in CI (FE-18).** **Open.**
- [ ] **A Lighthouse report of 90 or more, attached to the release (FE-20).** **Open.**
- [ ] **Legal pages live, and approved by all five departments (FE-22):** terms, privacy, the source and
  scraping policy, cookie consent. None of them is on `Frontend` yet. **Open.**
- [x] **Same-origin `/api` rewrite and `poweredByHeader: false`** in `frontend/apps/web/next.config.ts` on
  `Frontend`. The DevOps side is in [#84](https://github.com/SkillForge-app/SkillForge/pull/84).
- [ ] **The response headers checked in a browser:** log in, create a request, and watch the progress page. The
  CSP must block nothing ([security.md, Frontend](security.md#frontend-omar), step 4). **Open.**
- [ ] **`cross-spawn` pinned to 7.1.1** (cross-cutting 3). **Open.**
- [ ] **The DevOps-owned files handed back:** `compose.yaml`, `devops/compose.md`, `devops/docker/web.Dockerfile`,
  `.env.example` and `.gitignore` go back to the merge base, and the root `README.md` and the stray `ks…` file are
  removed ([compose.md, For Frontend](compose.md#for-frontend)). **Open:** all are still there at `4259274`.
- [ ] **A PR from `Frontend` into `main`, opened after `DevOps` has merged.** **Open.**

### DevOps

Spec checks: dashboards, alerts, budgets and the on-call rotation active; backups restored (with Data
Engineering); rollback rehearsed on production infrastructure.

- [x] **Monitoring, alerts to the Telegram on-call, and LLM cost alerts and budgets (OPS-10, OPS-17):**
  [#43](https://github.com/SkillForge-app/SkillForge/pull/43), [monitoring.md](monitoring.md). Whether they are
  active on the day is cross-cutting 6.
- [x] **On-call rotation and runbooks (OPS-18):** [#47](https://github.com/SkillForge-app/SkillForge/pull/47),
  with the status issue [#49](https://github.com/SkillForge-app/SkillForge/issues/49).
- [x] **Backups and the restore drill (OPS-12):** [#46](https://github.com/SkillForge-app/SkillForge/pull/46).
- [x] **Secrets management (OPS-05):** [#69](https://github.com/SkillForge-app/SkillForge/pull/69),
  [#70](https://github.com/SkillForge-app/SkillForge/pull/70). `secret-scan` passed in
  [run 47538238545](https://github.com/SkillForge-app/SkillForge/actions/runs/47538238545).
- [x] **Security scanning and HTTPS behind Codespaces (OPS-11):**
  [#75](https://github.com/SkillForge-app/SkillForge/pull/75).
- [x] **Release process (OPS-15):** [#71](https://github.com/SkillForge-app/SkillForge/pull/71).
- [x] **The real workers in compose (OPS-03):** [#84](https://github.com/SkillForge-app/SkillForge/pull/84).
- [ ] **Codespaces integration (OPS-03):** [#87](https://github.com/SkillForge-app/SkillForge/pull/87), open
  (cross-cutting 7). **Open.**
- [ ] **`DevOps` merged into `main`**, before `Frontend` (cross-cutting 1). **Open.**
- **Waiting on hosting decision:** OPS-04, OPS-06, OPS-07, OPS-08 and OPS-16, and OPS-13 through OPS-06
  ([above](#waiting-on-the-hosting-decision)).

## Sign-off

Each department's lead fills in one row at the meeting. Owners are named by GitHub handle only
([oncall.md](oncall.md)).

| Department | Owner (GitHub) | Date | Decision (go / no-go / go with conditions) | Notes (conditions: owner, date) |
|---|---|---|---|---|
| AI | `zaid2658a-debug` | | | |
| Backend | | | | |
| Data Engineering | | | | |
| Frontend | | | | |
| DevOps | `zaid2658a-debug` | | | |

**Delivery decision for 15 Dec:** ____ (go only if no department says no-go). **Meeting date:** ____.

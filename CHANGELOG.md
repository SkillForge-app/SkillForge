# Changelog

One section per release tag, newest first: the pull requests merged since the previous final release.
Written by `python3 devops/release/changelog.py update <tag>` (devops/release.md). Entries may be reworded;
keep each `(#N)` link, because the release workflow checks the list against git.

## v0.1.0-rc.4 (2026-12-31)

The fix for rc.3's real-mode test on staging: in real LLM mode the API gets the OpenRouter key too. It lists every
pull request so far, because there is no final release yet.

**Highlights since v0.1.0-rc.3** (#202):

DevOps
- In real LLM mode the API gets the OpenRouter key, as a compose secret like the worker (#202). The API calls
  models itself, synchronously: request analysis and safety screening on `POST /design-runs`, spec screening on
  `POST /runs`. On rc.3 each of those failed with `MissingApiKey`, so `POST /api/v1/design-runs` returned 503.
  compile-worker makes no model calls and gets no key. In fake mode no service gets a key; CI checks that for the
  API, and deploy-test checks that a real-mode render gives the key secret to the API and the worker only, and
  never in `environment:`.

Known limits
- Real mode is only for the team's own tests on staging. Staging is public and anyone can sign up, so it stays in
  fake mode otherwise (`llm-mode.sh`).
- The registry gap check embeds text in the API, which has no copy of the embedding model, so it is not expected to
  work in real mode yet; a follow-up.
- Retention integration (#157) is not in this release. It is deferred until after rc.3.
- Trivy ignores CVE-2026-120506 (orjson, no fixed release yet) until 2027-01-15 (#175, #176).
- Built from Backend `ff14b2e6c79ad5001b790baf61d65ab07093fceb` and Frontend
  `117b95506008f2e40fd7542b4d142a19935bc87b` (devops/release/sources.env), the same as rc.3.

### AI

- AI-01: add source licence and V1 target warnings ([#5](https://github.com/SkillForge-app/SkillForge/pull/5))
- AI-04: review seed benchmark skills ([#6](https://github.com/SkillForge-app/SkillForge/pull/6))
- AI: Track A + B (ai/ package) ([#4](https://github.com/SkillForge-app/SkillForge/pull/4))
- AI deps: fastembed 0.9.1, pillow 13.0.0, soupsieve 3.0.4 (exclude-newer 2026-10-25) ([#20](https://github.com/SkillForge-app/SkillForge/pull/20))
- AI-11: pgvector search turns on iterative scan and re-sorts (DE-02) ([#21](https://github.com/SkillForge-app/SkillForge/pull/21))
- AI-05, AI-19: live measurement reports and gate results ([#22](https://github.com/SkillForge-app/SkillForge/pull/22))
- AI-09/DE-08: licence rules for the corpus and DE's license column ([#23](https://github.com/SkillForge-app/SkillForge/pull/23))
- AI-04: release seed benchmark 1.0.0 ([#25](https://github.com/SkillForge-app/SkillForge/pull/25))
- AI: deps security fix, pgvector search fix, live results, licence docs ([#24](https://github.com/SkillForge-app/SkillForge/pull/24))
- AI-05: label review (7 changes, rules added) and gate rescored: kind 92% -> 88% ([#29](https://github.com/SkillForge-app/SkillForge/pull/29))
- AI-05: 54 new team-written requests (dev +30, new holdout 24), two labelling rules ([#37](https://github.com/SkillForge-app/SkillForge/pull/37))
- AI deps: litellm 1.108.3, filelock 4.2.1, soupsieve 4.0.1, setuptools 84.1.0 (exclude-newer 2026-11-08) ([#36](https://github.com/SkillForge-app/SkillForge/pull/36))
- AI review fixes: batch A, backend integration guide, AI-06 safety eval ([#27](https://github.com/SkillForge-app/SkillForge/pull/27))
- AI review fixes, batch B: F6, F7, F8, F22 (no contract change) ([#38](https://github.com/SkillForge-app/SkillForge/pull/38))
- AI review fixes, batch C1: pipeline and A3 contract (F2, F12, F10, F19, deadline_exceeded) ([#39](https://github.com/SkillForge-app/SkillForge/pull/39))
- AI-25: experiments reproducible from tracked runs (21 final: 18 reproduce, 3 pending merge) ([#41](https://github.com/SkillForge-app/SkillForge/pull/41))
- AI-21 runbook: Check and Escalate in every alert's section (for OPS-18) ([#48](https://github.com/SkillForge-app/SkillForge/pull/48))
- AI review fixes, batch C2: extraction contract (F8b, F9 with EXTRACTION_VERSION 2, F15) ([#40](https://github.com/SkillForge-app/SkillForge/pull/40))
- AI-07 pre-flight: safe, resumable architect gate run; architect/generate v2 ([#44](https://github.com/SkillForge-app/SkillForge/pull/44))
- AI-25: registry counts in test_reproduce derive from experiments.yaml; E5 limitation ([#50](https://github.com/SkillForge-app/SkillForge/pull/50))
- AI-12 + AI-13: Architect v1 with web knowledge and the reference writer, measured live (E15: both PASSED, fixture passages) ([#54](https://github.com/SkillForge-app/SkillForge/pull/54))
- AI-06 fix: safety prompt v3; hold-out 60/60, 0/40, 0/40 (evidence under the amended decision) ([#53](https://github.com/SkillForge-app/SkillForge/pull/53))
- AI-24: ratings -> optimizer priorities (contract A5 = B4, draft 0.1) ([#55](https://github.com/SkillForge-app/SkillForge/pull/55))
- AI-17 input: AI-14 trigger descriptions for the seed release ([#64](https://github.com/SkillForge-app/SkillForge/pull/64))
- AI-20: cost and latency per skill (writers on Haiku, Architect prompt cache, parallel writers; E17 target MET) ([#68](https://github.com/SkillForge-app/SkillForge/pull/68))
- AI-17: record E18 trigger accuracy evaluation ([#72](https://github.com/SkillForge-app/SkillForge/pull/72))
- AI-22: model and prompt documentation (parts A and B) ([#67](https://github.com/SkillForge-app/SkillForge/pull/67))
- AI: frontend integration contract (FE-08/09/10/11, FE-25/26), generated examples ([#45](https://github.com/SkillForge-app/SkillForge/pull/45))
- AI-06: screen_spec for hand-written SkillSpecs (BE-14) ([#95](https://github.com/SkillForge-app/SkillForge/pull/95))
- AI deps: filelock 4.3.0, lxml-html-clean 0.4.7 (Dependabot #61-#89, per-package cutoffs) ([#113](https://github.com/SkillForge-app/SkillForge/pull/113))
- AI-15: refined packages pass BE-09's package validator (E19 PASSED), stale AI docs ([#86](https://github.com/SkillForge-app/SkillForge/pull/86))
- AI-06: screen_spec rejects only the size overflow; other input errors fail closed ([#115](https://github.com/SkillForge-app/SkillForge/pull/115))
- AI harness: hard --max-cost spend cap for run/calibrate; record the model that answered each call ([#121](https://github.com/SkillForge-app/SkillForge/pull/121))
- AI-23: add priority-driven SkillSpec optimizer ([#107](https://github.com/SkillForge-app/SkillForge/pull/107))
- AI-16 (E20): live baseline on review-nda; harness runs become tracked, re-scored runs ([#129](https://github.com/SkillForge-app/SkillForge/pull/129))
- AI: FakePipeline's analysis echoes the request it was given ([#134](https://github.com/SkillForge-app/SkillForge/pull/134))
- AI-05: close without part B (done-when not met, v3 ships; E16 not run) ([#138](https://github.com/SkillForge-app/SkillForge/pull/138))
- AI-23 follow-ups: fake fixtures for a whole BE-22 optimization job; current generate.py refs in the prompts doc ([#140](https://github.com/SkillForge-app/SkillForge/pull/140))
- AI -> main: AI department (AI-01..AI-25 work to date) ([#96](https://github.com/SkillForge-app/SkillForge/pull/96))
- AI contract: the with-errors benchmark example counts its failed provider call in usage.errors ([#143](https://github.com/SkillForge-app/SkillForge/pull/143))
- AI-16: cross-model labels + E21 judge calibration on human labels (80.4%, passed) ([#139](https://github.com/SkillForge-app/SkillForge/pull/139))
- AI-23 (E22): live review-nda comparison, baseline vs optimizer candidate: candidate_eligible ([#155](https://github.com/SkillForge-app/SkillForge/pull/155))
- AI-18: enforce evaluation promotion gates ([#148](https://github.com/SkillForge-app/SkillForge/pull/148))
- AI-159: review fixes for #159 (label provenance, merge hashes, recomputed gate rates; E22 artifact regenerated) ([#171](https://github.com/SkillForge-app/SkillForge/pull/171))
- AI-159: call the calibration metric "Label agreement (not all human)" unless every label is human ([#174](https://github.com/SkillForge-app/SkillForge/pull/174))
- AI -> main: AI-16 calibration, AI-23 live compare, AI-18 promotion gates, contract usage.errors (#139, #155, #148, #143) ([#159](https://github.com/SkillForge-app/SkillForge/pull/159))

### Data Engineering

- DE-01: knowledge schema draft + views contract ([#7](https://github.com/SkillForge-app/SkillForge/pull/7))
- DE-02/DE-03: benchmark results and Backend review ([#17](https://github.com/SkillForge-app/SkillForge/pull/17))
- DE-04/05/06: pipeline, crawler, storage code, provenance check ([#18](https://github.com/SkillForge-app/SkillForge/pull/18))
- DE-04/05/07/08/09: duplicates, domain cache, licence policy, AI adapter, retention and monitoring ([#32](https://github.com/SkillForge-app/SkillForge/pull/32))
- DE: follow-ups after #32 (runbook, capacity plan, rebuild/quarantine proposals, small fixes) ([#52](https://github.com/SkillForge-app/SkillForge/pull/52))
- DE-04, DE-05, DE-13, DE-14: fetch causes, URL removal, daily command ([#65](https://github.com/SkillForge-app/SkillForge/pull/65))
- DE-03/04/05/07/13: re-fetch job, deny-list fixes, recorded rebuild rules ([#82](https://github.com/SkillForge-app/SkillForge/pull/82))
- DE-05: demo rows for knowledge_chunks (legal/contracts, NDA) for integration ([#85](https://github.com/SkillForge-app/SkillForge/pull/85))
- DE-05: the re-fetch job applies the failed-site and robots.txt rules ([#98](https://github.com/SkillForge-app/SkillForge/pull/98))
- DE docs: package key and retention, content removal, DE-12 answers, seed step ([#108](https://github.com/SkillForge-app/SkillForge/pull/108))
- DE-05: test_ai_adapter_real computes the extraction fingerprint from AI's config ([#135](https://github.com/SkillForge-app/SkillForge/pull/135))
- DE: quarantine v6 (SECURITY DEFINER), deny list wired to the crawler, crawl CLI, crawl_requests proposal   ([#144](https://github.com/SkillForge-app/SkillForge/pull/144))
- DE-12: analytics events contract v5 (five events, JSON Schemas, platforms[], failure_code, cost_usd) ([#153](https://github.com/SkillForge-app/SkillForge/pull/153))
- DE-12: review follow-ups (AI price note, failed-event cost and producer) ([#170](https://github.com/SkillForge-app/SkillForge/pull/170))

### DevOps

- OPS-01: Monorepo setup ([#1](https://github.com/SkillForge-app/SkillForge/pull/1))
- OPS-02: CI pipeline ([#2](https://github.com/SkillForge-app/SkillForge/pull/2))
- OPS-02: ai CI installs pgvector extra ([#3](https://github.com/SkillForge-app/SkillForge/pull/3))
- OPS-02: CI fixes (department-branch PRs, data DB, CODEOWNERS check) ([#8](https://github.com/SkillForge-app/SkillForge/pull/8))
- OPS-11: security scanning (Dependabot, CodeQL, Trivy) ([#9](https://github.com/SkillForge-app/SkillForge/pull/9))
- OPS-03: local stack (compose.yaml: postgres + pgvector, redis) ([#10](https://github.com/SkillForge-app/SkillForge/pull/10))
- OPS-03: frontend CI, web image and compose service ([#11](https://github.com/SkillForge-app/SkillForge/pull/11))
- OPS-03: api image, migrate and api services, worker placeholder ([#13](https://github.com/SkillForge-app/SkillForge/pull/13))
- OPS-02: backend CI with a test database; Dependabot for backend/ and data/ ([#15](https://github.com/SkillForge-app/SkillForge/pull/15))
- OPS-01: record mmtrabya as org owner and reviewer ([#19](https://github.com/SkillForge-app/SkillForge/pull/19))
- OPS-03: worker image + embedding model cache (placeholder worker) ([#28](https://github.com/SkillForge-app/SkillForge/pull/28))
- OPS: Codespaces demo environment and one-command demo ([#42](https://github.com/SkillForge-app/SkillForge/pull/42))
- OPS-10 + AI-21 + OPS-17: monitoring, AI alerts to Telegram on-call, LLM cost alerts ([#43](https://github.com/SkillForge-app/SkillForge/pull/43))
- OPS-12: objectstore profile (SeaweedFS), backup/restore and the restore drill ([#46](https://github.com/SkillForge-app/SkillForge/pull/46))
- OPS-18: runbooks for every alert, on-call policy, incident process, status page ([#47](https://github.com/SkillForge-app/SkillForge/pull/47))
- OPS-05: secrets management (GitHub environments, inventory, rotation) ([#69](https://github.com/SkillForge-app/SkillForge/pull/69))
- OPS-05: the on-call backup also approves production deployments ([#70](https://github.com/SkillForge-app/SkillForge/pull/70))
- OPS-15: release process (tags, changelog, approval gate) ([#71](https://github.com/SkillForge-app/SkillForge/pull/71))
- OPS-11: HTTPS behind Codespaces, department-branch Trivy, security evidence ([#75](https://github.com/SkillForge-app/SkillForge/pull/75))
- OPS-03: the real workers in compose, one Python image, integration day ([#84](https://github.com/SkillForge-app/SkillForge/pull/84))
- OPS-19: go-live checklist for the 15 Dec delivery ([#89](https://github.com/SkillForge-app/SkillForge/pull/89))
- OPS: run Data Engineering's ai_real tests in CI (data.yml ai-real job) ([#88](https://github.com/SkillForge-app/SkillForge/pull/88))
- OPS-14: evaluation sandbox (AI-16 runs inside it, fake mode) ([#93](https://github.com/SkillForge-app/SkillForge/pull/93))
- OPS: integration day in GitHub Codespaces (forwarded 9000 links, machine size, docs) ([#87](https://github.com/SkillForge-app/SkillForge/pull/87))
- OPS-13: performance environment for BE-19's load test (fake mode forced and checked) ([#99](https://github.com/SkillForge-app/SkillForge/pull/99))
- OPS-20: worker autoscaling (target, autoscaler, alerts, fake-mode evidence) ([#103](https://github.com/SkillForge-app/SkillForge/pull/103))
- OPS-09: scraping network (crawler isolated from the API, SSRF-safe egress, DE-14 schedule) ([#100](https://github.com/SkillForge-app/SkillForge/pull/100))
- OPS-14: the sandbox network gets no host address (inhibit_ipv4), with a regression check ([#112](https://github.com/SkillForge-app/SkillForge/pull/112))
- OPS: restore refuses a backup without the buckets, and non-empty buckets before the DB ([#114](https://github.com/SkillForge-app/SkillForge/pull/114))
- OPS: issue template for content removal requests ([#119](https://github.com/SkillForge-app/SkillForge/pull/119))
- OPS-09 follow-ups: opt-in crawler grants, deny-list volume, daily monitoring checks, normalise_url in the image ([#118](https://github.com/SkillForge-app/SkillForge/pull/118))
- OPS-13: perf run checks BE-19's agreed targets, with #105's load-test guard switched on ([#116](https://github.com/SkillForge-app/SkillForge/pull/116))
- OPS: skillforge-ledger, a write-once bucket with its own put/get key, in the backup ([#120](https://github.com/SkillForge-app/SkillForge/pull/120))
- OPS: integration-day --seed-demo, Dependabot skips the spaCy model, Prometheus scrapes the API ([#124](https://github.com/SkillForge-app/SkillForge/pull/124))
- OPS: package retention job (keep the last 5 versions, takedowns delete all; dry run unless --apply) ([#127](https://github.com/SkillForge-app/SkillForge/pull/127))
- OPS-13: pin the perf stack to Backend dbd16aa; per-phase timing breakdown in the perf summary ([#128](https://github.com/SkillForge-app/SkillForge/pull/128))
- OPS: the integration check logs in, and asks for the design run the fake pipeline answers ([#130](https://github.com/SkillForge-app/SkillForge/pull/130))
- OPS-13: unmeasured warm-up before the first perf mode ([#132](https://github.com/SkillForge-app/SkillForge/pull/132))
- OPS-19: go-live checklist evidence as of 13 Dec ([#133](https://github.com/SkillForge-app/SkillForge/pull/133))
- OPS: no secret-named variable reaches print in s3tool and the scraping inspect check (CodeQL alerts 49, 50) ([#136](https://github.com/SkillForge-app/SkillForge/pull/136))
- OPS-07: deploy a release tag to a Docker Compose host, with automatic rollback ([#137](https://github.com/SkillForge-app/SkillForge/pull/137))
- OPS: log checks read logs before grepping (no SIGPIPE flakes: integration check, perf, scraping); api gets SKILLFORGE_LLM_BACKEND ([#142](https://github.com/SkillForge-app/SkillForge/pull/142))
- OPS: CodeQL skips ai/tests/fixtures/pages (saved third-party HTML) ([#149](https://github.com/SkillForge-app/SkillForge/pull/149))
- OPS-13: lift BE-13's per-user quota in the perf stack only, so BE-19 measures the system ([#150](https://github.com/SkillForge-app/SkillForge/pull/150))
- OPS: package retention deletes only Backend's pending_deletion rows and reports through report_package_deletion ([#151](https://github.com/SkillForge-app/SkillForge/pull/151))
- OPS: retention grace = presigned TTL + margin from config; Backend's grant as a deployment step ([#154](https://github.com/SkillForge-app/SkillForge/pull/154))
- OPS-04: staging on AWS (eu-north-1, Free plan), planned and not applied ([#158](https://github.com/SkillForge-app/SkillForge/pull/158))
- OPS-12: restore replays the takedown ledger from the live ledger, and exits 4 if it can't ([#161](https://github.com/SkillForge-app/SkillForge/pull/161))
- OPS-04: security group descriptions without apostrophes, and a CI test for them ([#163](https://github.com/SkillForge-app/SkillForge/pull/163))
- OPS: #162 review fixes: retention deletion guards, release tag trust ([#169](https://github.com/SkillForge-app/SkillForge/pull/169))
- OPS: retention verifies the approval's run on GitHub before deleting (#162 follow-up) ([#173](https://github.com/SkillForge-app/SkillForge/pull/173))
- OPS: time-boxed Trivy ignore for CVE-2026-120506 (orjson, no fix yet), expires 2027-01-15 ([#176](https://github.com/SkillForge-app/SkillForge/pull/176))
- OPS: smoke.sh signs in; Backend APP_ENV=production on staging; pin Backend ff14b2e (rc.2 rehearsal fixes) ([#177](https://github.com/SkillForge-app/SkillForge/pull/177))
- OPS-10/OPS-03 follow-up: APIErrorRateHigh, API dashboard row, login checks, Backend key docs ([#178](https://github.com/SkillForge-app/SkillForge/pull/178))
- OPS: #162 access review fixes: private deploy output, recent retention approval, strict APP_ENV ([#180](https://github.com/SkillForge-app/SkillForge/pull/180))
- OPS: deploy-staging's tag checkout has an origin remote (rc.2 deploy fix) ([#191](https://github.com/SkillForge-app/SkillForge/pull/191))
- OPS: aws check runs deploy-staging's tag checkout and fetches the pinned sources (#191 regression check) ([#193](https://github.com/SkillForge-app/SkillForge/pull/193))
- OPS: first staging release plan (v0.1.0-rc.2): tag, steps, release notes, smoke checklist ([#164](https://github.com/SkillForge-app/SkillForge/pull/164))
- OPS-16: AWS staging is the demo/production environment; uptime check with Telegram alerts ([#165](https://github.com/SkillForge-app/SkillForge/pull/165))
- OPS-08: a preview per Frontend PR on Cloudflare Workers (free), /api proxied to staging ([#166](https://github.com/SkillForge-app/SkillForge/pull/166))
- OPS: staging LLM mode switch, and daily backups to S3 (applied 29 Dec) ([#168](https://github.com/SkillForge-app/SkillForge/pull/168))
- OPS: real LLM mode gives the api the OpenRouter key too (rc.3 503 MissingApiKey) ([#202](https://github.com/SkillForge-app/SkillForge/pull/202))

### Dependencies

- chore(deps): bump the actions group across 1 directory with 4 updates ([#16](https://github.com/SkillForge-app/SkillForge/pull/16))
- chore(deps): bump astral-sh/setup-uv from 10.3.2 to 10.3.3 in the actions group ([#26](https://github.com/SkillForge-app/SkillForge/pull/26))
- chore(deps): bump the actions group with 3 updates ([#34](https://github.com/SkillForge-app/SkillForge/pull/34))

### Other

- docs: local stack describes the root compose.yaml only ([#12](https://github.com/SkillForge-app/SkillForge/pull/12))
- Sync main into AI (seed 1.0.0, CI updates) ([#35](https://github.com/SkillForge-app/SkillForge/pull/35))
- Ai 16 evaluation harness ([#31](https://github.com/SkillForge-app/SkillForge/pull/31))
- Ai 15 package check ([#30](https://github.com/SkillForge-app/SkillForge/pull/30))
- Execution recipes for the headless runners (Backend) ([#66](https://github.com/SkillForge-app/SkillForge/pull/66))
- DevOps -> main: DevOps department (OPS-01,02,03,05,10,11,12,14,15,17,18; OPS-19 checklist) ([#97](https://github.com/SkillForge-app/SkillForge/pull/97))
- DevOps -> main: second DevOps release (ledger bucket + versioning #120, package retention #127, OPS-09 follow-ups #118, content removal #119, OPS-13 #116 #128 #132, seed/integration login #124 #130, OPS-19 evidence #133, CodeQL fix #136, OPS-07 deploy #137) ([#131](https://github.com/SkillForge-app/SkillForge/pull/131))
- DevOps -> main: log-check flake fix (#142), CodeQL fixture skip (#149), perf quota for BE-19 (#150), package retention on Backend's lifecycle (#151) ([#152](https://github.com/SkillForge-app/SkillForge/pull/152))
- Trivy: time-boxed ignore for CVE-2026-120506 (orjson, no fix yet), expires 2027-01-15 ([#175](https://github.com/SkillForge-app/SkillForge/pull/175))
- Merge main into DevOps: current ai/ after #159 ([#179](https://github.com/SkillForge-app/SkillForge/pull/179))
- DevOps -> main: retention grace + grant step (#154), OPS-04 AWS staging (#158), ledger replay gate (#161) ([#162](https://github.com/SkillForge-app/SkillForge/pull/162))
- Release v0.1.0-rc.2 ([#190](https://github.com/SkillForge-app/SkillForge/pull/190))
- Merge main into DevOps: Release v0.1.0-rc.2 (#190) and the deploy-staging origin fix (#191) ([#192](https://github.com/SkillForge-app/SkillForge/pull/192))
- DevOps -> main: rc.2 follow-ups (#164 #165 #166 #168 #191-sync #193) ([#194](https://github.com/SkillForge-app/SkillForge/pull/194))
- Release: pin Frontend 117b955 (#182) for v0.1.0-rc.3 ([#197](https://github.com/SkillForge-app/SkillForge/pull/197))
- Release v0.1.0-rc.3 ([#199](https://github.com/SkillForge-app/SkillForge/pull/199))

## v0.1.0-rc.3 (2026-12-29)

The release that wires the web app to the API on AWS staging. It lists every pull request so far, because there is
no final release yet.

**Highlights since v0.1.0-rc.2** (DevOps → main #194, the Frontend pin #197, the deploy fix #191):

Frontend
- The pinned Frontend moves from `4259274` to `117b955`, the merge of Frontend #182 (#197). Sign-up and sign-in
  call Backend's auth endpoints and keep the session token; `/skills/new` creates a project and a design run;
  progress streams over SSE with reconnects; `needs_input` questions are loaded and answered; each compiled
  package downloads with the user's token. Frontend CI passed at #182's head (format, API types, lint, typecheck,
  tests, build).

DevOps
- deploy-staging's tag checkout has an `origin` remote, so it can fetch the pinned sources (#191, the rc.2 deploy
  fix). The `aws` check now runs that checkout against a real tag and fetches both sources (#193).
- Staging's daily backup: the host uploads one archive a day to a private, versioned, encrypted S3 bucket, and may
  only write under `daily/`. Archives are kept 14 days, plus 14 for noncurrent versions. `llm-mode.sh` switches
  staging between the fake and the real LLM; Terraform no longer owns that setting (#168). Applied on 29 Dec; the
  first archive is in S3.
- Uptime: a scheduled check of staging that alerts the on-call Telegram chat (#165). Schedules run from `main`
  only, so it starts with this release's `main`.
- Previews: one Cloudflare Workers preview per Frontend PR, with `/api` proxied to staging (#166). It deploys only
  for PRs whose tree has `frontend/`.
- The rc.2 release plan and smoke checklist, including the integration check's exports on the host (#164).

Known limits
- The browser flow has not been tested end to end against Backend `ff14b2e` yet; that is rc.3's smoke step.
- Staging is public and anyone can sign up, so the LLM stays in fake mode: every design run completes with the
  canned example, and refusals and clarifying questions appear only with the real LLM.
- Retention integration (#157) is not in this release. It is deferred until after rc.3.
- Trivy ignores CVE-2026-120506 (orjson, no fixed release yet) until 2027-01-15 (#175, #176).
- Built from Backend `ff14b2e6c79ad5001b790baf61d65ab07093fceb` and Frontend
  `117b95506008f2e40fd7542b4d142a19935bc87b` (devops/release/sources.env).

### AI

- AI-01: add source licence and V1 target warnings ([#5](https://github.com/SkillForge-app/SkillForge/pull/5))
- AI-04: review seed benchmark skills ([#6](https://github.com/SkillForge-app/SkillForge/pull/6))
- AI: Track A + B (ai/ package) ([#4](https://github.com/SkillForge-app/SkillForge/pull/4))
- AI deps: fastembed 0.9.1, pillow 13.0.0, soupsieve 3.0.4 (exclude-newer 2026-10-25) ([#20](https://github.com/SkillForge-app/SkillForge/pull/20))
- AI-11: pgvector search turns on iterative scan and re-sorts (DE-02) ([#21](https://github.com/SkillForge-app/SkillForge/pull/21))
- AI-05, AI-19: live measurement reports and gate results ([#22](https://github.com/SkillForge-app/SkillForge/pull/22))
- AI-09/DE-08: licence rules for the corpus and DE's license column ([#23](https://github.com/SkillForge-app/SkillForge/pull/23))
- AI-04: release seed benchmark 1.0.0 ([#25](https://github.com/SkillForge-app/SkillForge/pull/25))
- AI: deps security fix, pgvector search fix, live results, licence docs ([#24](https://github.com/SkillForge-app/SkillForge/pull/24))
- AI-05: label review (7 changes, rules added) and gate rescored: kind 92% -> 88% ([#29](https://github.com/SkillForge-app/SkillForge/pull/29))
- AI-05: 54 new team-written requests (dev +30, new holdout 24), two labelling rules ([#37](https://github.com/SkillForge-app/SkillForge/pull/37))
- AI deps: litellm 1.108.3, filelock 4.2.1, soupsieve 4.0.1, setuptools 84.1.0 (exclude-newer 2026-11-08) ([#36](https://github.com/SkillForge-app/SkillForge/pull/36))
- AI review fixes: batch A, backend integration guide, AI-06 safety eval ([#27](https://github.com/SkillForge-app/SkillForge/pull/27))
- AI review fixes, batch B: F6, F7, F8, F22 (no contract change) ([#38](https://github.com/SkillForge-app/SkillForge/pull/38))
- AI review fixes, batch C1: pipeline and A3 contract (F2, F12, F10, F19, deadline_exceeded) ([#39](https://github.com/SkillForge-app/SkillForge/pull/39))
- AI-25: experiments reproducible from tracked runs (21 final: 18 reproduce, 3 pending merge) ([#41](https://github.com/SkillForge-app/SkillForge/pull/41))
- AI-21 runbook: Check and Escalate in every alert's section (for OPS-18) ([#48](https://github.com/SkillForge-app/SkillForge/pull/48))
- AI review fixes, batch C2: extraction contract (F8b, F9 with EXTRACTION_VERSION 2, F15) ([#40](https://github.com/SkillForge-app/SkillForge/pull/40))
- AI-07 pre-flight: safe, resumable architect gate run; architect/generate v2 ([#44](https://github.com/SkillForge-app/SkillForge/pull/44))
- AI-25: registry counts in test_reproduce derive from experiments.yaml; E5 limitation ([#50](https://github.com/SkillForge-app/SkillForge/pull/50))
- AI-12 + AI-13: Architect v1 with web knowledge and the reference writer, measured live (E15: both PASSED, fixture passages) ([#54](https://github.com/SkillForge-app/SkillForge/pull/54))
- AI-06 fix: safety prompt v3; hold-out 60/60, 0/40, 0/40 (evidence under the amended decision) ([#53](https://github.com/SkillForge-app/SkillForge/pull/53))
- AI-24: ratings -> optimizer priorities (contract A5 = B4, draft 0.1) ([#55](https://github.com/SkillForge-app/SkillForge/pull/55))
- AI-17 input: AI-14 trigger descriptions for the seed release ([#64](https://github.com/SkillForge-app/SkillForge/pull/64))
- AI-20: cost and latency per skill (writers on Haiku, Architect prompt cache, parallel writers; E17 target MET) ([#68](https://github.com/SkillForge-app/SkillForge/pull/68))
- AI-17: record E18 trigger accuracy evaluation ([#72](https://github.com/SkillForge-app/SkillForge/pull/72))
- AI-22: model and prompt documentation (parts A and B) ([#67](https://github.com/SkillForge-app/SkillForge/pull/67))
- AI: frontend integration contract (FE-08/09/10/11, FE-25/26), generated examples ([#45](https://github.com/SkillForge-app/SkillForge/pull/45))
- AI-06: screen_spec for hand-written SkillSpecs (BE-14) ([#95](https://github.com/SkillForge-app/SkillForge/pull/95))
- AI deps: filelock 4.3.0, lxml-html-clean 0.4.7 (Dependabot #61-#89, per-package cutoffs) ([#113](https://github.com/SkillForge-app/SkillForge/pull/113))
- AI-15: refined packages pass BE-09's package validator (E19 PASSED), stale AI docs ([#86](https://github.com/SkillForge-app/SkillForge/pull/86))
- AI-06: screen_spec rejects only the size overflow; other input errors fail closed ([#115](https://github.com/SkillForge-app/SkillForge/pull/115))
- AI harness: hard --max-cost spend cap for run/calibrate; record the model that answered each call ([#121](https://github.com/SkillForge-app/SkillForge/pull/121))
- AI-23: add priority-driven SkillSpec optimizer ([#107](https://github.com/SkillForge-app/SkillForge/pull/107))
- AI-16 (E20): live baseline on review-nda; harness runs become tracked, re-scored runs ([#129](https://github.com/SkillForge-app/SkillForge/pull/129))
- AI: FakePipeline's analysis echoes the request it was given ([#134](https://github.com/SkillForge-app/SkillForge/pull/134))
- AI-05: close without part B (done-when not met, v3 ships; E16 not run) ([#138](https://github.com/SkillForge-app/SkillForge/pull/138))
- AI-23 follow-ups: fake fixtures for a whole BE-22 optimization job; current generate.py refs in the prompts doc ([#140](https://github.com/SkillForge-app/SkillForge/pull/140))
- AI -> main: AI department (AI-01..AI-25 work to date) ([#96](https://github.com/SkillForge-app/SkillForge/pull/96))
- AI contract: the with-errors benchmark example counts its failed provider call in usage.errors ([#143](https://github.com/SkillForge-app/SkillForge/pull/143))
- AI-16: cross-model labels + E21 judge calibration on human labels (80.4%, passed) ([#139](https://github.com/SkillForge-app/SkillForge/pull/139))
- AI-23 (E22): live review-nda comparison, baseline vs optimizer candidate: candidate_eligible ([#155](https://github.com/SkillForge-app/SkillForge/pull/155))
- AI-18: enforce evaluation promotion gates ([#148](https://github.com/SkillForge-app/SkillForge/pull/148))
- AI-159: review fixes for #159 (label provenance, merge hashes, recomputed gate rates; E22 artifact regenerated) ([#171](https://github.com/SkillForge-app/SkillForge/pull/171))
- AI-159: call the calibration metric "Label agreement (not all human)" unless every label is human ([#174](https://github.com/SkillForge-app/SkillForge/pull/174))
- AI -> main: AI-16 calibration, AI-23 live compare, AI-18 promotion gates, contract usage.errors (#139, #155, #148, #143) ([#159](https://github.com/SkillForge-app/SkillForge/pull/159))

### Data Engineering

- DE-01: knowledge schema draft + views contract ([#7](https://github.com/SkillForge-app/SkillForge/pull/7))
- DE-02/DE-03: benchmark results and Backend review ([#17](https://github.com/SkillForge-app/SkillForge/pull/17))
- DE-04/05/06: pipeline, crawler, storage code, provenance check ([#18](https://github.com/SkillForge-app/SkillForge/pull/18))
- DE-04/05/07/08/09: duplicates, domain cache, licence policy, AI adapter, retention and monitoring ([#32](https://github.com/SkillForge-app/SkillForge/pull/32))
- DE: follow-ups after #32 (runbook, capacity plan, rebuild/quarantine proposals, small fixes) ([#52](https://github.com/SkillForge-app/SkillForge/pull/52))
- DE-04, DE-05, DE-13, DE-14: fetch causes, URL removal, daily command ([#65](https://github.com/SkillForge-app/SkillForge/pull/65))
- DE-03/04/05/07/13: re-fetch job, deny-list fixes, recorded rebuild rules ([#82](https://github.com/SkillForge-app/SkillForge/pull/82))
- DE-05: demo rows for knowledge_chunks (legal/contracts, NDA) for integration ([#85](https://github.com/SkillForge-app/SkillForge/pull/85))
- DE-05: the re-fetch job applies the failed-site and robots.txt rules ([#98](https://github.com/SkillForge-app/SkillForge/pull/98))
- DE docs: package key and retention, content removal, DE-12 answers, seed step ([#108](https://github.com/SkillForge-app/SkillForge/pull/108))
- DE-05: test_ai_adapter_real computes the extraction fingerprint from AI's config ([#135](https://github.com/SkillForge-app/SkillForge/pull/135))
- DE: quarantine v6 (SECURITY DEFINER), deny list wired to the crawler, crawl CLI, crawl_requests proposal   ([#144](https://github.com/SkillForge-app/SkillForge/pull/144))
- DE-12: analytics events contract v5 (five events, JSON Schemas, platforms[], failure_code, cost_usd) ([#153](https://github.com/SkillForge-app/SkillForge/pull/153))
- DE-12: review follow-ups (AI price note, failed-event cost and producer) ([#170](https://github.com/SkillForge-app/SkillForge/pull/170))

### DevOps

- OPS-01: Monorepo setup ([#1](https://github.com/SkillForge-app/SkillForge/pull/1))
- OPS-02: CI pipeline ([#2](https://github.com/SkillForge-app/SkillForge/pull/2))
- OPS-02: ai CI installs pgvector extra ([#3](https://github.com/SkillForge-app/SkillForge/pull/3))
- OPS-02: CI fixes (department-branch PRs, data DB, CODEOWNERS check) ([#8](https://github.com/SkillForge-app/SkillForge/pull/8))
- OPS-11: security scanning (Dependabot, CodeQL, Trivy) ([#9](https://github.com/SkillForge-app/SkillForge/pull/9))
- OPS-03: local stack (compose.yaml: postgres + pgvector, redis) ([#10](https://github.com/SkillForge-app/SkillForge/pull/10))
- OPS-03: frontend CI, web image and compose service ([#11](https://github.com/SkillForge-app/SkillForge/pull/11))
- OPS-03: api image, migrate and api services, worker placeholder ([#13](https://github.com/SkillForge-app/SkillForge/pull/13))
- OPS-02: backend CI with a test database; Dependabot for backend/ and data/ ([#15](https://github.com/SkillForge-app/SkillForge/pull/15))
- OPS-01: record mmtrabya as org owner and reviewer ([#19](https://github.com/SkillForge-app/SkillForge/pull/19))
- OPS-03: worker image + embedding model cache (placeholder worker) ([#28](https://github.com/SkillForge-app/SkillForge/pull/28))
- OPS: Codespaces demo environment and one-command demo ([#42](https://github.com/SkillForge-app/SkillForge/pull/42))
- OPS-10 + AI-21 + OPS-17: monitoring, AI alerts to Telegram on-call, LLM cost alerts ([#43](https://github.com/SkillForge-app/SkillForge/pull/43))
- OPS-12: objectstore profile (SeaweedFS), backup/restore and the restore drill ([#46](https://github.com/SkillForge-app/SkillForge/pull/46))
- OPS-18: runbooks for every alert, on-call policy, incident process, status page ([#47](https://github.com/SkillForge-app/SkillForge/pull/47))
- OPS-05: secrets management (GitHub environments, inventory, rotation) ([#69](https://github.com/SkillForge-app/SkillForge/pull/69))
- OPS-05: the on-call backup also approves production deployments ([#70](https://github.com/SkillForge-app/SkillForge/pull/70))
- OPS-15: release process (tags, changelog, approval gate) ([#71](https://github.com/SkillForge-app/SkillForge/pull/71))
- OPS-11: HTTPS behind Codespaces, department-branch Trivy, security evidence ([#75](https://github.com/SkillForge-app/SkillForge/pull/75))
- OPS-03: the real workers in compose, one Python image, integration day ([#84](https://github.com/SkillForge-app/SkillForge/pull/84))
- OPS-19: go-live checklist for the 15 Dec delivery ([#89](https://github.com/SkillForge-app/SkillForge/pull/89))
- OPS: run Data Engineering's ai_real tests in CI (data.yml ai-real job) ([#88](https://github.com/SkillForge-app/SkillForge/pull/88))
- OPS-14: evaluation sandbox (AI-16 runs inside it, fake mode) ([#93](https://github.com/SkillForge-app/SkillForge/pull/93))
- OPS: integration day in GitHub Codespaces (forwarded 9000 links, machine size, docs) ([#87](https://github.com/SkillForge-app/SkillForge/pull/87))
- OPS-13: performance environment for BE-19's load test (fake mode forced and checked) ([#99](https://github.com/SkillForge-app/SkillForge/pull/99))
- OPS-20: worker autoscaling (target, autoscaler, alerts, fake-mode evidence) ([#103](https://github.com/SkillForge-app/SkillForge/pull/103))
- OPS-09: scraping network (crawler isolated from the API, SSRF-safe egress, DE-14 schedule) ([#100](https://github.com/SkillForge-app/SkillForge/pull/100))
- OPS-14: the sandbox network gets no host address (inhibit_ipv4), with a regression check ([#112](https://github.com/SkillForge-app/SkillForge/pull/112))
- OPS: restore refuses a backup without the buckets, and non-empty buckets before the DB ([#114](https://github.com/SkillForge-app/SkillForge/pull/114))
- OPS: issue template for content removal requests ([#119](https://github.com/SkillForge-app/SkillForge/pull/119))
- OPS-09 follow-ups: opt-in crawler grants, deny-list volume, daily monitoring checks, normalise_url in the image ([#118](https://github.com/SkillForge-app/SkillForge/pull/118))
- OPS-13: perf run checks BE-19's agreed targets, with #105's load-test guard switched on ([#116](https://github.com/SkillForge-app/SkillForge/pull/116))
- OPS: skillforge-ledger, a write-once bucket with its own put/get key, in the backup ([#120](https://github.com/SkillForge-app/SkillForge/pull/120))
- OPS: integration-day --seed-demo, Dependabot skips the spaCy model, Prometheus scrapes the API ([#124](https://github.com/SkillForge-app/SkillForge/pull/124))
- OPS: package retention job (keep the last 5 versions, takedowns delete all; dry run unless --apply) ([#127](https://github.com/SkillForge-app/SkillForge/pull/127))
- OPS-13: pin the perf stack to Backend dbd16aa; per-phase timing breakdown in the perf summary ([#128](https://github.com/SkillForge-app/SkillForge/pull/128))
- OPS: the integration check logs in, and asks for the design run the fake pipeline answers ([#130](https://github.com/SkillForge-app/SkillForge/pull/130))
- OPS-13: unmeasured warm-up before the first perf mode ([#132](https://github.com/SkillForge-app/SkillForge/pull/132))
- OPS-19: go-live checklist evidence as of 13 Dec ([#133](https://github.com/SkillForge-app/SkillForge/pull/133))
- OPS: no secret-named variable reaches print in s3tool and the scraping inspect check (CodeQL alerts 49, 50) ([#136](https://github.com/SkillForge-app/SkillForge/pull/136))
- OPS-07: deploy a release tag to a Docker Compose host, with automatic rollback ([#137](https://github.com/SkillForge-app/SkillForge/pull/137))
- OPS: log checks read logs before grepping (no SIGPIPE flakes: integration check, perf, scraping); api gets SKILLFORGE_LLM_BACKEND ([#142](https://github.com/SkillForge-app/SkillForge/pull/142))
- OPS: CodeQL skips ai/tests/fixtures/pages (saved third-party HTML) ([#149](https://github.com/SkillForge-app/SkillForge/pull/149))
- OPS-13: lift BE-13's per-user quota in the perf stack only, so BE-19 measures the system ([#150](https://github.com/SkillForge-app/SkillForge/pull/150))
- OPS: package retention deletes only Backend's pending_deletion rows and reports through report_package_deletion ([#151](https://github.com/SkillForge-app/SkillForge/pull/151))
- OPS: retention grace = presigned TTL + margin from config; Backend's grant as a deployment step ([#154](https://github.com/SkillForge-app/SkillForge/pull/154))
- OPS-04: staging on AWS (eu-north-1, Free plan), planned and not applied ([#158](https://github.com/SkillForge-app/SkillForge/pull/158))
- OPS-12: restore replays the takedown ledger from the live ledger, and exits 4 if it can't ([#161](https://github.com/SkillForge-app/SkillForge/pull/161))
- OPS-04: security group descriptions without apostrophes, and a CI test for them ([#163](https://github.com/SkillForge-app/SkillForge/pull/163))
- OPS: #162 review fixes: retention deletion guards, release tag trust ([#169](https://github.com/SkillForge-app/SkillForge/pull/169))
- OPS: retention verifies the approval's run on GitHub before deleting (#162 follow-up) ([#173](https://github.com/SkillForge-app/SkillForge/pull/173))
- OPS: time-boxed Trivy ignore for CVE-2026-120506 (orjson, no fix yet), expires 2027-01-15 ([#176](https://github.com/SkillForge-app/SkillForge/pull/176))
- OPS: smoke.sh signs in; Backend APP_ENV=production on staging; pin Backend ff14b2e (rc.2 rehearsal fixes) ([#177](https://github.com/SkillForge-app/SkillForge/pull/177))
- OPS-10/OPS-03 follow-up: APIErrorRateHigh, API dashboard row, login checks, Backend key docs ([#178](https://github.com/SkillForge-app/SkillForge/pull/178))
- OPS: #162 access review fixes: private deploy output, recent retention approval, strict APP_ENV ([#180](https://github.com/SkillForge-app/SkillForge/pull/180))
- OPS: deploy-staging's tag checkout has an origin remote (rc.2 deploy fix) ([#191](https://github.com/SkillForge-app/SkillForge/pull/191))
- OPS: aws check runs deploy-staging's tag checkout and fetches the pinned sources (#191 regression check) ([#193](https://github.com/SkillForge-app/SkillForge/pull/193))
- OPS: first staging release plan (v0.1.0-rc.2): tag, steps, release notes, smoke checklist ([#164](https://github.com/SkillForge-app/SkillForge/pull/164))
- OPS-16: AWS staging is the demo/production environment; uptime check with Telegram alerts ([#165](https://github.com/SkillForge-app/SkillForge/pull/165))
- OPS-08: a preview per Frontend PR on Cloudflare Workers (free), /api proxied to staging ([#166](https://github.com/SkillForge-app/SkillForge/pull/166))
- OPS: staging LLM mode switch, and daily backups to S3 (applied 29 Dec) ([#168](https://github.com/SkillForge-app/SkillForge/pull/168))

### Dependencies

- chore(deps): bump the actions group across 1 directory with 4 updates ([#16](https://github.com/SkillForge-app/SkillForge/pull/16))
- chore(deps): bump astral-sh/setup-uv from 10.3.2 to 10.3.3 in the actions group ([#26](https://github.com/SkillForge-app/SkillForge/pull/26))
- chore(deps): bump the actions group with 3 updates ([#34](https://github.com/SkillForge-app/SkillForge/pull/34))

### Other

- docs: local stack describes the root compose.yaml only ([#12](https://github.com/SkillForge-app/SkillForge/pull/12))
- Sync main into AI (seed 1.0.0, CI updates) ([#35](https://github.com/SkillForge-app/SkillForge/pull/35))
- Ai 16 evaluation harness ([#31](https://github.com/SkillForge-app/SkillForge/pull/31))
- Ai 15 package check ([#30](https://github.com/SkillForge-app/SkillForge/pull/30))
- Execution recipes for the headless runners (Backend) ([#66](https://github.com/SkillForge-app/SkillForge/pull/66))
- DevOps -> main: DevOps department (OPS-01,02,03,05,10,11,12,14,15,17,18; OPS-19 checklist) ([#97](https://github.com/SkillForge-app/SkillForge/pull/97))
- DevOps -> main: second DevOps release (ledger bucket + versioning #120, package retention #127, OPS-09 follow-ups #118, content removal #119, OPS-13 #116 #128 #132, seed/integration login #124 #130, OPS-19 evidence #133, CodeQL fix #136, OPS-07 deploy #137) ([#131](https://github.com/SkillForge-app/SkillForge/pull/131))
- DevOps -> main: log-check flake fix (#142), CodeQL fixture skip (#149), perf quota for BE-19 (#150), package retention on Backend's lifecycle (#151) ([#152](https://github.com/SkillForge-app/SkillForge/pull/152))
- Trivy: time-boxed ignore for CVE-2026-120506 (orjson, no fix yet), expires 2027-01-15 ([#175](https://github.com/SkillForge-app/SkillForge/pull/175))
- Merge main into DevOps: current ai/ after #159 ([#179](https://github.com/SkillForge-app/SkillForge/pull/179))
- DevOps -> main: retention grace + grant step (#154), OPS-04 AWS staging (#158), ledger replay gate (#161) ([#162](https://github.com/SkillForge-app/SkillForge/pull/162))
- Release v0.1.0-rc.2 ([#190](https://github.com/SkillForge-app/SkillForge/pull/190))
- Merge main into DevOps: Release v0.1.0-rc.2 (#190) and the deploy-staging origin fix (#191) ([#192](https://github.com/SkillForge-app/SkillForge/pull/192))
- DevOps -> main: rc.2 follow-ups (#164 #165 #166 #168 #191-sync #193) ([#194](https://github.com/SkillForge-app/SkillForge/pull/194))
- Release: pin Frontend 117b955 (#182) for v0.1.0-rc.3 ([#197](https://github.com/SkillForge-app/SkillForge/pull/197))

## v0.1.0-rc.2 (2026-12-29)

The first release deployed to AWS staging. It lists every pull request so far, because there is no final release yet.

**Highlights since v0.1.0-rc.1** (AI → main #159, DevOps → main #162):

AI
- AI's 25 tasks are complete; AI-05 was closed without meeting its done-when (kind 86% vs 90%), prompt v3 ships.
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
  approval's run on GitHub first (#173), and that run must be from the last 7 days (#180).
- Restore: `restore.sh` replays the takedown ledger after a restore. Exit 4 means the data is restored but the
  registry must stay closed (#161). The Backend pin has the replay (#160), so the replay can run.
- Backend runs with `APP_ENV=production` on staging, with Backend's production checks: an https `PUBLIC_BASE_URL`
  and two separate login secrets. `smoke.sh` signs in, because Backend keeps projects to their owner (#177).
  `deploy.sh` refuses to deploy unless `APP_ENV` is exactly `staging` or `production` (#180).
- The staging deploy's public Actions log shows only exit codes, tags and commits; the host's full output stays in
  AWS (#180).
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

### AI

- AI-01: add source licence and V1 target warnings ([#5](https://github.com/SkillForge-app/SkillForge/pull/5))
- AI-04: review seed benchmark skills ([#6](https://github.com/SkillForge-app/SkillForge/pull/6))
- AI: Track A + B (ai/ package) ([#4](https://github.com/SkillForge-app/SkillForge/pull/4))
- AI deps: fastembed 0.9.1, pillow 13.0.0, soupsieve 3.0.4 (exclude-newer 2026-10-25) ([#20](https://github.com/SkillForge-app/SkillForge/pull/20))
- AI-11: pgvector search turns on iterative scan and re-sorts (DE-02) ([#21](https://github.com/SkillForge-app/SkillForge/pull/21))
- AI-05, AI-19: live measurement reports and gate results ([#22](https://github.com/SkillForge-app/SkillForge/pull/22))
- AI-09/DE-08: licence rules for the corpus and DE's license column ([#23](https://github.com/SkillForge-app/SkillForge/pull/23))
- AI-04: release seed benchmark 1.0.0 ([#25](https://github.com/SkillForge-app/SkillForge/pull/25))
- AI: deps security fix, pgvector search fix, live results, licence docs ([#24](https://github.com/SkillForge-app/SkillForge/pull/24))
- AI-05: label review (7 changes, rules added) and gate rescored: kind 92% -> 88% ([#29](https://github.com/SkillForge-app/SkillForge/pull/29))
- AI-05: 54 new team-written requests (dev +30, new holdout 24), two labelling rules ([#37](https://github.com/SkillForge-app/SkillForge/pull/37))
- AI deps: litellm 1.108.3, filelock 4.2.1, soupsieve 4.0.1, setuptools 84.1.0 (exclude-newer 2026-11-08) ([#36](https://github.com/SkillForge-app/SkillForge/pull/36))
- AI review fixes: batch A, backend integration guide, AI-06 safety eval ([#27](https://github.com/SkillForge-app/SkillForge/pull/27))
- AI review fixes, batch B: F6, F7, F8, F22 (no contract change) ([#38](https://github.com/SkillForge-app/SkillForge/pull/38))
- AI review fixes, batch C1: pipeline and A3 contract (F2, F12, F10, F19, deadline_exceeded) ([#39](https://github.com/SkillForge-app/SkillForge/pull/39))
- AI-25: experiments reproducible from tracked runs (21 final: 18 reproduce, 3 pending merge) ([#41](https://github.com/SkillForge-app/SkillForge/pull/41))
- AI-21 runbook: Check and Escalate in every alert's section (for OPS-18) ([#48](https://github.com/SkillForge-app/SkillForge/pull/48))
- AI review fixes, batch C2: extraction contract (F8b, F9 with EXTRACTION_VERSION 2, F15) ([#40](https://github.com/SkillForge-app/SkillForge/pull/40))
- AI-07 pre-flight: safe, resumable architect gate run; architect/generate v2 ([#44](https://github.com/SkillForge-app/SkillForge/pull/44))
- AI-25: registry counts in test_reproduce derive from experiments.yaml; E5 limitation ([#50](https://github.com/SkillForge-app/SkillForge/pull/50))
- AI-12 + AI-13: Architect v1 with web knowledge and the reference writer, measured live (E15: both PASSED, fixture passages) ([#54](https://github.com/SkillForge-app/SkillForge/pull/54))
- AI-06 fix: safety prompt v3; hold-out 60/60, 0/40, 0/40 (evidence under the amended decision) ([#53](https://github.com/SkillForge-app/SkillForge/pull/53))
- AI-24: ratings -> optimizer priorities (contract A5 = B4, draft 0.1) ([#55](https://github.com/SkillForge-app/SkillForge/pull/55))
- AI-17 input: AI-14 trigger descriptions for the seed release ([#64](https://github.com/SkillForge-app/SkillForge/pull/64))
- AI-20: cost and latency per skill (writers on Haiku, Architect prompt cache, parallel writers; E17 target MET) ([#68](https://github.com/SkillForge-app/SkillForge/pull/68))
- AI-17: record E18 trigger accuracy evaluation ([#72](https://github.com/SkillForge-app/SkillForge/pull/72))
- AI-22: model and prompt documentation (parts A and B) ([#67](https://github.com/SkillForge-app/SkillForge/pull/67))
- AI: frontend integration contract (FE-08/09/10/11, FE-25/26), generated examples ([#45](https://github.com/SkillForge-app/SkillForge/pull/45))
- AI-06: screen_spec for hand-written SkillSpecs (BE-14) ([#95](https://github.com/SkillForge-app/SkillForge/pull/95))
- AI deps: filelock 4.3.0, lxml-html-clean 0.4.7 (Dependabot #61-#89, per-package cutoffs) ([#113](https://github.com/SkillForge-app/SkillForge/pull/113))
- AI-15: refined packages pass BE-09's package validator (E19 PASSED), stale AI docs ([#86](https://github.com/SkillForge-app/SkillForge/pull/86))
- AI-06: screen_spec rejects only the size overflow; other input errors fail closed ([#115](https://github.com/SkillForge-app/SkillForge/pull/115))
- AI harness: hard --max-cost spend cap for run/calibrate; record the model that answered each call ([#121](https://github.com/SkillForge-app/SkillForge/pull/121))
- AI-23: add priority-driven SkillSpec optimizer ([#107](https://github.com/SkillForge-app/SkillForge/pull/107))
- AI-16 (E20): live baseline on review-nda; harness runs become tracked, re-scored runs ([#129](https://github.com/SkillForge-app/SkillForge/pull/129))
- AI: FakePipeline's analysis echoes the request it was given ([#134](https://github.com/SkillForge-app/SkillForge/pull/134))
- AI-05: close without part B (done-when not met, v3 ships; E16 not run) ([#138](https://github.com/SkillForge-app/SkillForge/pull/138))
- AI-23 follow-ups: fake fixtures for a whole BE-22 optimization job; current generate.py refs in the prompts doc ([#140](https://github.com/SkillForge-app/SkillForge/pull/140))
- AI -> main: AI department (AI-01..AI-25 work to date) ([#96](https://github.com/SkillForge-app/SkillForge/pull/96))
- AI contract: the with-errors benchmark example counts its failed provider call in usage.errors ([#143](https://github.com/SkillForge-app/SkillForge/pull/143))
- AI-16: cross-model labels + E21 judge calibration on human labels (80.4%, passed) ([#139](https://github.com/SkillForge-app/SkillForge/pull/139))
- AI-23 (E22): live review-nda comparison, baseline vs optimizer candidate: candidate_eligible ([#155](https://github.com/SkillForge-app/SkillForge/pull/155))
- AI-18: enforce evaluation promotion gates ([#148](https://github.com/SkillForge-app/SkillForge/pull/148))
- AI-159: review fixes for #159 (label provenance, merge hashes, recomputed gate rates; E22 artifact regenerated) ([#171](https://github.com/SkillForge-app/SkillForge/pull/171))
- AI-159: call the calibration metric "Label agreement (not all human)" unless every label is human ([#174](https://github.com/SkillForge-app/SkillForge/pull/174))
- AI -> main: AI-16 calibration, AI-23 live compare, AI-18 promotion gates, contract usage.errors (#139, #155, #148, #143) ([#159](https://github.com/SkillForge-app/SkillForge/pull/159))
- Ai 16 evaluation harness ([#31](https://github.com/SkillForge-app/SkillForge/pull/31))
- Ai 15 package check ([#30](https://github.com/SkillForge-app/SkillForge/pull/30))
- Execution recipes for the headless runners (Backend) ([#66](https://github.com/SkillForge-app/SkillForge/pull/66))
- Trivy: time-boxed ignore for CVE-2026-120506 (orjson, no fix yet), expires 2027-01-15 ([#175](https://github.com/SkillForge-app/SkillForge/pull/175))

### Data Engineering

- DE-01: knowledge schema draft + views contract ([#7](https://github.com/SkillForge-app/SkillForge/pull/7))
- DE-02/DE-03: benchmark results and Backend review ([#17](https://github.com/SkillForge-app/SkillForge/pull/17))
- DE-04/05/06: pipeline, crawler, storage code, provenance check ([#18](https://github.com/SkillForge-app/SkillForge/pull/18))
- DE-04/05/07/08/09: duplicates, domain cache, licence policy, AI adapter, retention and monitoring ([#32](https://github.com/SkillForge-app/SkillForge/pull/32))
- DE: follow-ups after #32 (runbook, capacity plan, rebuild/quarantine proposals, small fixes) ([#52](https://github.com/SkillForge-app/SkillForge/pull/52))
- DE-04, DE-05, DE-13, DE-14: fetch causes, URL removal, daily command ([#65](https://github.com/SkillForge-app/SkillForge/pull/65))
- DE-03/04/05/07/13: re-fetch job, deny-list fixes, recorded rebuild rules ([#82](https://github.com/SkillForge-app/SkillForge/pull/82))
- DE-05: demo rows for knowledge_chunks (legal/contracts, NDA) for integration ([#85](https://github.com/SkillForge-app/SkillForge/pull/85))
- DE-05: the re-fetch job applies the failed-site and robots.txt rules ([#98](https://github.com/SkillForge-app/SkillForge/pull/98))
- DE docs: package key and retention, content removal, DE-12 answers, seed step ([#108](https://github.com/SkillForge-app/SkillForge/pull/108))
- DE-05: test_ai_adapter_real computes the extraction fingerprint from AI's config ([#135](https://github.com/SkillForge-app/SkillForge/pull/135))
- DE: quarantine v6 (SECURITY DEFINER), deny list wired to the crawler, crawl CLI, crawl_requests proposal   ([#144](https://github.com/SkillForge-app/SkillForge/pull/144))
- DE-12: analytics events contract v5 (five events, JSON Schemas, platforms[], failure_code, cost_usd) ([#153](https://github.com/SkillForge-app/SkillForge/pull/153))
- DE-12: review follow-ups (AI price note, failed-event cost and producer) ([#170](https://github.com/SkillForge-app/SkillForge/pull/170))

### DevOps

- OPS-01: Monorepo setup ([#1](https://github.com/SkillForge-app/SkillForge/pull/1))
- OPS-02: CI pipeline ([#2](https://github.com/SkillForge-app/SkillForge/pull/2))
- OPS-02: ai CI installs pgvector extra ([#3](https://github.com/SkillForge-app/SkillForge/pull/3))
- OPS-02: CI fixes (department-branch PRs, data DB, CODEOWNERS check) ([#8](https://github.com/SkillForge-app/SkillForge/pull/8))
- OPS-11: security scanning (Dependabot, CodeQL, Trivy) ([#9](https://github.com/SkillForge-app/SkillForge/pull/9))
- OPS-03: local stack (compose.yaml: postgres + pgvector, redis) ([#10](https://github.com/SkillForge-app/SkillForge/pull/10))
- OPS-03: frontend CI, web image and compose service ([#11](https://github.com/SkillForge-app/SkillForge/pull/11))
- OPS-03: api image, migrate and api services, worker placeholder ([#13](https://github.com/SkillForge-app/SkillForge/pull/13))
- OPS-02: backend CI with a test database; Dependabot for backend/ and data/ ([#15](https://github.com/SkillForge-app/SkillForge/pull/15))
- OPS-01: record mmtrabya as org owner and reviewer ([#19](https://github.com/SkillForge-app/SkillForge/pull/19))
- OPS-03: worker image + embedding model cache (placeholder worker) ([#28](https://github.com/SkillForge-app/SkillForge/pull/28))
- OPS: Codespaces demo environment and one-command demo ([#42](https://github.com/SkillForge-app/SkillForge/pull/42))
- OPS-10 + AI-21 + OPS-17: monitoring, AI alerts to Telegram on-call, LLM cost alerts ([#43](https://github.com/SkillForge-app/SkillForge/pull/43))
- OPS-12: objectstore profile (SeaweedFS), backup/restore and the restore drill ([#46](https://github.com/SkillForge-app/SkillForge/pull/46))
- OPS-18: runbooks for every alert, on-call policy, incident process, status page ([#47](https://github.com/SkillForge-app/SkillForge/pull/47))
- OPS-05: secrets management (GitHub environments, inventory, rotation) ([#69](https://github.com/SkillForge-app/SkillForge/pull/69))
- OPS-05: the on-call backup also approves production deployments ([#70](https://github.com/SkillForge-app/SkillForge/pull/70))
- OPS-15: release process (tags, changelog, approval gate) ([#71](https://github.com/SkillForge-app/SkillForge/pull/71))
- OPS-11: HTTPS behind Codespaces, department-branch Trivy, security evidence ([#75](https://github.com/SkillForge-app/SkillForge/pull/75))
- OPS-03: the real workers in compose, one Python image, integration day ([#84](https://github.com/SkillForge-app/SkillForge/pull/84))
- OPS-19: go-live checklist for the 15 Dec delivery ([#89](https://github.com/SkillForge-app/SkillForge/pull/89))
- OPS: run Data Engineering's ai_real tests in CI (data.yml ai-real job) ([#88](https://github.com/SkillForge-app/SkillForge/pull/88))
- OPS-14: evaluation sandbox (AI-16 runs inside it, fake mode) ([#93](https://github.com/SkillForge-app/SkillForge/pull/93))
- OPS: integration day in GitHub Codespaces (forwarded 9000 links, machine size, docs) ([#87](https://github.com/SkillForge-app/SkillForge/pull/87))
- OPS-13: performance environment for BE-19's load test (fake mode forced and checked) ([#99](https://github.com/SkillForge-app/SkillForge/pull/99))
- OPS-20: worker autoscaling (target, autoscaler, alerts, fake-mode evidence) ([#103](https://github.com/SkillForge-app/SkillForge/pull/103))
- OPS-09: scraping network (crawler isolated from the API, SSRF-safe egress, DE-14 schedule) ([#100](https://github.com/SkillForge-app/SkillForge/pull/100))
- OPS-14: the sandbox network gets no host address (inhibit_ipv4), with a regression check ([#112](https://github.com/SkillForge-app/SkillForge/pull/112))
- OPS: restore refuses a backup without the buckets, and non-empty buckets before the DB ([#114](https://github.com/SkillForge-app/SkillForge/pull/114))
- OPS: issue template for content removal requests ([#119](https://github.com/SkillForge-app/SkillForge/pull/119))
- OPS-09 follow-ups: opt-in crawler grants, deny-list volume, daily monitoring checks, normalise_url in the image ([#118](https://github.com/SkillForge-app/SkillForge/pull/118))
- OPS-13: perf run checks BE-19's agreed targets, with #105's load-test guard switched on ([#116](https://github.com/SkillForge-app/SkillForge/pull/116))
- OPS: skillforge-ledger, a write-once bucket with its own put/get key, in the backup ([#120](https://github.com/SkillForge-app/SkillForge/pull/120))
- OPS: integration-day --seed-demo, Dependabot skips the spaCy model, Prometheus scrapes the API ([#124](https://github.com/SkillForge-app/SkillForge/pull/124))
- OPS: package retention job (keep the last 5 versions, takedowns delete all; dry run unless --apply) ([#127](https://github.com/SkillForge-app/SkillForge/pull/127))
- OPS-13: pin the perf stack to Backend dbd16aa; per-phase timing breakdown in the perf summary ([#128](https://github.com/SkillForge-app/SkillForge/pull/128))
- OPS: the integration check logs in, and asks for the design run the fake pipeline answers ([#130](https://github.com/SkillForge-app/SkillForge/pull/130))
- OPS-13: unmeasured warm-up before the first perf mode ([#132](https://github.com/SkillForge-app/SkillForge/pull/132))
- OPS-19: go-live checklist evidence as of 13 Dec ([#133](https://github.com/SkillForge-app/SkillForge/pull/133))
- OPS: no secret-named variable reaches print in s3tool and the scraping inspect check (CodeQL alerts 49, 50) ([#136](https://github.com/SkillForge-app/SkillForge/pull/136))
- OPS-07: deploy a release tag to a Docker Compose host, with automatic rollback ([#137](https://github.com/SkillForge-app/SkillForge/pull/137))
- OPS: log checks read logs before grepping (no SIGPIPE flakes: integration check, perf, scraping); api gets SKILLFORGE_LLM_BACKEND ([#142](https://github.com/SkillForge-app/SkillForge/pull/142))
- OPS: CodeQL skips ai/tests/fixtures/pages (saved third-party HTML) ([#149](https://github.com/SkillForge-app/SkillForge/pull/149))
- OPS-13: lift BE-13's per-user quota in the perf stack only, so BE-19 measures the system ([#150](https://github.com/SkillForge-app/SkillForge/pull/150))
- OPS: package retention deletes only Backend's pending_deletion rows and reports through report_package_deletion ([#151](https://github.com/SkillForge-app/SkillForge/pull/151))
- OPS: retention grace = presigned TTL + margin from config; Backend's grant as a deployment step ([#154](https://github.com/SkillForge-app/SkillForge/pull/154))
- OPS-04: staging on AWS (eu-north-1, Free plan), planned and not applied ([#158](https://github.com/SkillForge-app/SkillForge/pull/158))
- OPS-12: restore replays the takedown ledger from the live ledger, and exits 4 if it can't ([#161](https://github.com/SkillForge-app/SkillForge/pull/161))
- OPS-04: security group descriptions without apostrophes, and a CI test for them ([#163](https://github.com/SkillForge-app/SkillForge/pull/163))
- OPS: #162 review fixes: retention deletion guards, release tag trust ([#169](https://github.com/SkillForge-app/SkillForge/pull/169))
- OPS: retention verifies the approval's run on GitHub before deleting (#162 follow-up) ([#173](https://github.com/SkillForge-app/SkillForge/pull/173))
- OPS: time-boxed Trivy ignore for CVE-2026-120506 (orjson, no fix yet), expires 2027-01-15 ([#176](https://github.com/SkillForge-app/SkillForge/pull/176))
- OPS: smoke.sh signs in; Backend APP_ENV=production on staging; pin Backend ff14b2e (rc.2 rehearsal fixes) ([#177](https://github.com/SkillForge-app/SkillForge/pull/177))
- OPS-10/OPS-03 follow-up: APIErrorRateHigh, API dashboard row, login checks, Backend key docs ([#178](https://github.com/SkillForge-app/SkillForge/pull/178))
- OPS: #162 access review fixes: private deploy output, recent retention approval, strict APP_ENV ([#180](https://github.com/SkillForge-app/SkillForge/pull/180))

### Dependencies

- chore(deps): bump the actions group across 1 directory with 4 updates ([#16](https://github.com/SkillForge-app/SkillForge/pull/16))
- chore(deps): bump astral-sh/setup-uv from 10.3.2 to 10.3.3 in the actions group ([#26](https://github.com/SkillForge-app/SkillForge/pull/26))
- chore(deps): bump the actions group with 3 updates ([#34](https://github.com/SkillForge-app/SkillForge/pull/34))

### Other

- docs: local stack describes the root compose.yaml only ([#12](https://github.com/SkillForge-app/SkillForge/pull/12))
- Sync main into AI (seed 1.0.0, CI updates) ([#35](https://github.com/SkillForge-app/SkillForge/pull/35))
- DevOps -> main: DevOps department (OPS-01,02,03,05,10,11,12,14,15,17,18; OPS-19 checklist) ([#97](https://github.com/SkillForge-app/SkillForge/pull/97))
- DevOps -> main: second DevOps release (ledger bucket + versioning #120, package retention #127, OPS-09 follow-ups #118, content removal #119, OPS-13 #116 #128 #132, seed/integration login #124 #130, OPS-19 evidence #133, CodeQL fix #136, OPS-07 deploy #137) ([#131](https://github.com/SkillForge-app/SkillForge/pull/131))
- DevOps -> main: log-check flake fix (#142), CodeQL fixture skip (#149), perf quota for BE-19 (#150), package retention on Backend's lifecycle (#151) ([#152](https://github.com/SkillForge-app/SkillForge/pull/152))
- Merge main into DevOps: current ai/ after #159 ([#179](https://github.com/SkillForge-app/SkillForge/pull/179))
- DevOps -> main: retention grace + grant step (#154), OPS-04 AWS staging (#158), ledger replay gate (#161) ([#162](https://github.com/SkillForge-app/SkillForge/pull/162))

## v0.1.0-rc.1 (2026-12-05)

The first release: every pull request so far.

### AI

- AI-01: add source licence and V1 target warnings ([#5](https://github.com/SkillForge-app/SkillForge/pull/5))
- AI-04: review seed benchmark skills ([#6](https://github.com/SkillForge-app/SkillForge/pull/6))
- AI: Track A + B (ai/ package) ([#4](https://github.com/SkillForge-app/SkillForge/pull/4))
- AI deps: fastembed 0.9.1, pillow 13.0.0, soupsieve 3.0.4 (exclude-newer 2026-10-25) ([#20](https://github.com/SkillForge-app/SkillForge/pull/20))
- AI-11: pgvector search turns on iterative scan and re-sorts (DE-02) ([#21](https://github.com/SkillForge-app/SkillForge/pull/21))
- AI-05, AI-19: live measurement reports and gate results ([#22](https://github.com/SkillForge-app/SkillForge/pull/22))
- AI-09/DE-08: licence rules for the corpus and DE's license column ([#23](https://github.com/SkillForge-app/SkillForge/pull/23))
- AI-04: release seed benchmark 1.0.0 ([#25](https://github.com/SkillForge-app/SkillForge/pull/25))
- AI: deps security fix, pgvector search fix, live results, licence docs ([#24](https://github.com/SkillForge-app/SkillForge/pull/24))

### Data Engineering

- DE-01: knowledge schema draft + views contract ([#7](https://github.com/SkillForge-app/SkillForge/pull/7))
- DE-02/DE-03: benchmark results and Backend review ([#17](https://github.com/SkillForge-app/SkillForge/pull/17))
- DE-04/05/06: pipeline, crawler, storage code, provenance check ([#18](https://github.com/SkillForge-app/SkillForge/pull/18))

### DevOps

- OPS-01: Monorepo setup ([#1](https://github.com/SkillForge-app/SkillForge/pull/1))
- OPS-02: CI pipeline ([#2](https://github.com/SkillForge-app/SkillForge/pull/2))
- OPS-02: ai CI installs pgvector extra ([#3](https://github.com/SkillForge-app/SkillForge/pull/3))
- OPS-02: CI fixes (department-branch PRs, data DB, CODEOWNERS check) ([#8](https://github.com/SkillForge-app/SkillForge/pull/8))
- OPS-11: security scanning (Dependabot, CodeQL, Trivy) ([#9](https://github.com/SkillForge-app/SkillForge/pull/9))
- OPS-03: local stack (compose.yaml: postgres + pgvector, redis) ([#10](https://github.com/SkillForge-app/SkillForge/pull/10))
- OPS-03: frontend CI, web image and compose service ([#11](https://github.com/SkillForge-app/SkillForge/pull/11))
- OPS-03: api image, migrate and api services, worker placeholder ([#13](https://github.com/SkillForge-app/SkillForge/pull/13))
- OPS-02: backend CI with a test database; Dependabot for backend/ and data/ ([#15](https://github.com/SkillForge-app/SkillForge/pull/15))
- OPS-01: record mmtrabya as org owner and reviewer ([#19](https://github.com/SkillForge-app/SkillForge/pull/19))
- OPS-03: worker image + embedding model cache (placeholder worker) ([#28](https://github.com/SkillForge-app/SkillForge/pull/28))
- OPS: Codespaces demo environment and one-command demo ([#42](https://github.com/SkillForge-app/SkillForge/pull/42))
- OPS-10 + AI-21 + OPS-17: monitoring, AI alerts to Telegram on-call, LLM cost alerts ([#43](https://github.com/SkillForge-app/SkillForge/pull/43))
- OPS-12: objectstore profile (SeaweedFS), backup/restore and the restore drill ([#46](https://github.com/SkillForge-app/SkillForge/pull/46))
- OPS-18: runbooks for every alert, on-call policy, incident process, status page ([#47](https://github.com/SkillForge-app/SkillForge/pull/47))
- OPS-05: secrets management (GitHub environments, inventory, rotation) ([#69](https://github.com/SkillForge-app/SkillForge/pull/69))
- OPS-05: the on-call backup also approves production deployments ([#70](https://github.com/SkillForge-app/SkillForge/pull/70))

### Dependencies

- chore(deps): bump the actions group across 1 directory with 4 updates ([#16](https://github.com/SkillForge-app/SkillForge/pull/16))
- chore(deps): bump astral-sh/setup-uv from 10.3.2 to 10.3.3 in the actions group ([#26](https://github.com/SkillForge-app/SkillForge/pull/26))
- chore(deps): bump the actions group with 3 updates ([#34](https://github.com/SkillForge-app/SkillForge/pull/34))

### Other

- docs: local stack describes the root compose.yaml only ([#12](https://github.com/SkillForge-app/SkillForge/pull/12))

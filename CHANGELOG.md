# Changelog

One section per release tag, newest first: the pull requests merged since the previous final release.
Written by `python3 devops/release/changelog.py update <tag>` (devops/release.md). Entries may be reworded;
keep each `(#N)` link, because the release workflow checks the list against git.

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

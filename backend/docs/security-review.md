# BE-17 - Backend Security Review

## Status

Implementation and local regression testing completed.
Security approval and deployment verification remain pending.

Dependencies: OPS-11.
Base: BE-16 on integration/be-06-to-be-10.

## Security controls implemented

- Authentication on protected API routes.
- Project ownership authorization.
- Administrative authorization for benchmark and scorecard operations.
- Cross-user access protection for projects, repositories,
  spec versions, compilation runs and design runs.
- JWT expiry and access revalidation during SSE streaming.
- Benchmark input validation at API and worker boundaries.
- Compiler template allowlist.
- Platform schema path traversal protection.
- Artifact path validation and bounded package downloads.
- Sanitized internal error responses and exception logging.
- Production API documentation disabled.
- Security response headers and authenticated cache prevention.
- Configured public OAuth callback base URL.
- Non-root backend Dockerfile.
- Project ownership database migration.

## OWASP Top 10 review

Review framework: OWASP Top 10 (2021).

| Category | Evidence | Status |
|---|---|---|
| A01 Broken Access Control | JWT, ownership, RBAC, cross-user tests | Local controls tested |
| A02 Cryptographic Failures | Existing password hashing, JWT and session controls | Deployment verification pending |
| A03 Injection | Input validation, template allowlist, path validation | B701 review pending |
| A04 Insecure Design | Ownership policy, bounded artifacts and benchmark configuration | Policy approval pending |
| A05 Security Misconfiguration | Security headers, disabled production docs, non-root Dockerfile | Container verification pending |
| A06 Vulnerable Components | Dependency lock and previous dependency audit | Final Trivy and dependency scan pending |
| A07 Authentication Failures | JWT validation, active-user checks, OAuth callback configuration | Live OAuth verification pending |
| A08 Software and Data Integrity Failures | Package checksums and deterministic artifacts | Deployment integrity review pending |
| A09 Logging and Monitoring Failures | Sanitized errors and reduced exception disclosure | BE-18 observability pending |
| A10 SSRF | No confirmed backend repository-fetch path in reviewed code | Integrated outbound-network review pending |

## Local regression evidence

Before the final SSE header adjustment:

- 632 tests passed.
- 9 tests skipped.
- 7 warnings.
- 2 subtests passed.
- API line coverage: 93.53%.
- Compiler line coverage: 97.09%.
- Both coverage gates exceeded 80%.
- Ruff passed.
- Mypy passed for 72 source files.
- Alembic single head: be17_project_ownership.
- Benchmark follow-up: 75 tests passed.

## Bandit findings

### B701 - High, medium confidence

The compiler intentionally renders Markdown instruction files.
HTML escaping would change code and instruction content.

Controls:
- Explicit allowlist of four Markdown templates.
- StrictUndefined.
- Default escaping for non-Markdown templates.
- Template traversal rejection tests.
- Markdown character preservation tests.

Disposition: candidate false positive for Markdown artifact generation.
Requires confirmation that downstream rendering is safely sanitized.
Not dismissed. DevOps and Frontend review pending.

### B106 - Low

The reported literal is a public OAuth token endpoint URL,
not a password or credential.

Disposition: candidate false positive, pending review.

### B404 and B603 - Low

Subprocess execution is used by the compilation worker.
Command construction, argument validation, execution environment
and runtime permissions require final review.

Disposition: open for review.

## Decisions requiring approval

- New projects belong to their authenticated creator.
- Legacy projects without owners are accessible to administrators only.
- Administrators can access all projects.
- Benchmark and scorecard endpoints are administrator-only.
- Compilation result submission is administrator-only.
- Benchmark concurrency: 1 to 8.
- Benchmark budget: default USD 1, maximum USD 5.
- Benchmark budgets are soft limits, not guaranteed spending caps.
- Artifact download limit: 20 MiB.

## Remaining verification

- Run skipped AI integration tests with compatible AI dependencies.
- Run Linux-specific RQ timeout and symlink tests.
- Verify non-root Docker runtime and writable artifact directory.
- Run Trivy, CodeQL and secret scanning on the integrated branch.
- Review Markdown rendering in the Frontend.
- Verify live OAuth and same-origin deployment.
- Revalidate after BE-11 through BE-15 are integrated.
- Resolve or formally approve security findings.

## Sign-off

Backend implementation: ready for review after final regression.
Backend reviewer: pending.
DevOps reviewer: pending.
Frontend security confirmation: pending.
AI budget policy confirmation: pending.

BE-17 is not formally complete until the checklist is approved
and no high-severity findings remain open.

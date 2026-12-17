# BE-20: Production Configuration and Migration Safety

## Overview

This task introduces production configuration validation,
dependency readiness checks, guarded database migrations,
and isolated database testing.

## Deployment configuration

Deployments must explicitly set APP_ENV to staging or production.

Required settings:

| Variable | Requirement |
|---|---|
| APP_ENV | staging or production |
| DEBUG | false |
| DATABASE_URL | PostgreSQL URL using postgresql+psycopg |
| REDIS_URL | Valid redis or rediss URL |
| PUBLIC_BASE_URL | HTTPS origin |
| JWT_SECRET_KEY | Independent secret, at least 32 bytes |
| SESSION_SECRET_KEY | Independent secret, at least 32 bytes |

Secrets must be supplied through the deployment secret manager.
Never commit actual credentials.

GitHub and Google OAuth credentials are optional, but each
provider must have both its client ID and client secret configured.

Development and test environments retain their existing behavior.

APP_ENV defaults to development when omitted. Deployment
configuration must therefore set it explicitly.

## Worker configuration

| Variable | Default |
|---|---:|
| JWT_ACCESS_TOKEN_EXPIRE_MINUTES | 30 |
| JOB_MAX_ATTEMPTS | 3 |
| JOB_TIMEOUT_SECONDS | 300 |
| DESIGN_JOB_TIMEOUT_SECONDS | 900 |
| JOB_RETRY_DELAY_SECONDS | 10 |
| JOB_RETRY_MAX_DELAY_SECONDS | 30 |
| JOB_POLL_INTERVAL_SECONDS | 3 |

Numeric settings must be positive.
The maximum retry delay cannot be smaller than the initial delay.

## Health and readiness

- GET /health: application liveness.
- GET /ready: PostgreSQL and Redis connectivity.
- Ready responses return HTTP 200.
- Dependency failures return HTTP 503.

Readiness responses must not expose credentials or connection errors.

Readiness does not verify worker availability, object storage,
AI provider availability, or migration compatibility.

## Database migrations

Migrations must run as a separate deployment step before
starting the new application version.

From the repository root:

    python -m alembic -c backend/alembic.ini heads
    python -m alembic -c backend/alembic.ini current
    python -m alembic -c backend/alembic.ini upgrade head

Online migrations use a PostgreSQL advisory lock to prevent
concurrent cooperating migration processes.

| Variable | Default | Maximum |
|---|---:|---:|
| MIGRATION_LOCK_TIMEOUT_MS | 5000 | 60000 |
| MIGRATION_STATEMENT_TIMEOUT_MS | 300000 | 3600000 |

The guard restores session timeout settings and releases
the advisory lock after execution.

The statement timeout applies to individual statements,
not the entire deployment.

Offline SQL generation does not acquire the advisory lock.

The migration guard does not guarantee that every future
schema change will be compatible with a rolling deployment.

## Deployment sequence

1. Verify the deployment environment and secrets.
2. Confirm backup availability and recovery readiness.
3. Check the current database revision.
4. Review migration compatibility with the running application.
5. Execute the separate migration step.
6. Start the new application version.
7. Verify health and readiness.
8. Perform authenticated smoke tests.
9. Monitor errors, latency, and worker execution.
10. Complete the rollout only after verification.

If migration execution fails, stop the rollout and investigate.

## Backup and recovery

Production backup scheduling, retention, object storage recovery,
RPO, and RTO are coordinated with DevOps under OPS-12.

A local PostgreSQL backup and restore rehearsal was completed.

Production recovery must follow the approved DevOps runbook.

Do not automatically downgrade a production database.
Database restoration requires an approved recovery procedure.

## Local migration rehearsal

The migration from be17_project_ownership to
be18_job_trace_context was rehearsed against an isolated
local PostgreSQL database.

The local rehearsal included application requests,
migration execution, and old/new application compatibility.

This is local evidence only, not staging acceptance.

## Test isolation

Database integration tests use explicit test database guards.
Local regression testing used an isolated PostgreSQL database
and a dedicated Redis instance.

No production database or paid AI generation was required.

## Local verification

| Check | Result |
|---|---|
| Backend regression | 747 passed |
| Failed tests | 0 |
| Skipped tests | 9 |
| Subtests | 2 passed |
| API coverage | 93.56% |
| Compiler coverage | 97.09% |
| Combined coverage | 95% rounded |
| Ruff | Passed |
| Mypy | 83 source files passed |
| Dependency lock | 102 packages |
| Migration head | be18_job_trace_context |

## Known limitations

- Six AI integration tests were skipped because AI modules
  were unavailable in the regression environment.
- Two symbolic-link tests were skipped on Windows.
- One RQ timeout test requires Linux.
- Eight dependency or API deprecation warnings were reported.
- Local verification does not replace CI or staging verification.
- Production configuration validation requires explicit APP_ENV.
- Migration locking is cooperative.
- Future migrations require individual compatibility review.

## Dependencies and acceptance

- OPS-12: Backup and disaster recovery.
- OPS-16: Production deployment and rolling release strategy.

The final BE-20 acceptance criterion is a zero-downtime
migration rehearsal on staging.

Local implementation and verification are complete, subject
to final code review and CI.

Staging acceptance remains pending DevOps coordination.

Integration with BE-11 through BE-15 and outstanding backend
review changes must be verified before final merge.

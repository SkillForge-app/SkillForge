# SkillForge Backend

## BE-06: Job Queue and Workers

The backend supports asynchronous compilation, design,
and benchmark execution.

### Architecture

- FastAPI for API endpoints.
- PostgreSQL for persistent job states.
- Redis and RQ for design and benchmark queues.
- Dedicated subprocesses for compilation execution.
- PostgreSQL advisory locks for compilation job protection.

### Compilation Job Lifecycle

queued -> running -> completed

Failed transient executions may return to the queued state
until the maximum number of attempts is reached.

After exhausting all attempts, the job is marked as failed
with a recorded failure reason.

### Features

- Configurable retry policy.
- Delayed retry scheduling.
- Compilation execution timeouts.
- Recovery of expired compilation jobs.
- PostgreSQL advisory locks.
- Partial artifact cleanup.
- Queue failure callbacks.
- Stale callback protection.
- Design execution identity verification.
- Persistent job status and failure reasons.

### Environment Variables

| Variable | Default |
|---|---|
| REDIS_URL | redis://localhost:6379/0 |
| JOB_MAX_ATTEMPTS | 3 |
| JOB_TIMEOUT_SECONDS | 300 |
| JOB_RETRY_DELAY_SECONDS | 10 |
| JOB_RETRY_MAX_DELAY_SECONDS | 30 |
| JOB_POLL_INTERVAL_SECONDS | 3 |

DATABASE_URL must point to the configured PostgreSQL database.

### Database Migrations

From the repository root:

```bash
cd backend
python -m alembic upgrade head
cd ..
```

### Start the API

```bash
python -m uvicorn backend.app.main:app --reload
```

### Start the Compilation Worker

```bash
python -m backend.app.worker
```

### Start the Redis Queue Worker

```bash
python -m backend.app.design_worker
```

The Redis worker processes design and benchmark jobs.

Windows uses RQ SimpleWorker for local development.
Linux uses the standard RQ Worker.

### Run Quality Checks

```bash
python -m ruff check --config backend/pyproject.toml backend/app
python -m mypy --config-file backend/pyproject.toml backend/app
python -m pytest backend/tests -q
```

### Validation Results

Local development validation:

- Ruff: passed.
- Mypy: 51 source files checked successfully.
- Pytest: 203 passed, 1 skipped, 5 warnings.
- Database migration upgrade and downgrade: passed.
- Real Redis retry test: passed.
- Real Redis failure callback test: passed.
- PostgreSQL failure handler integration: passed.
- Design initialization retries: passed.
- Benchmark preparation retries: passed.
- Real worker retry exhaustion and failure persistence: passed.
- Redis worker timeout and PostgreSQL failure persistence: passed.
- Compilation subprocess execution: passed.
- Compilation timeout and retry lifecycle: passed.

### Retry and Timeout Guarantees

- Compilation jobs retry transient failures with configurable delays.
- Design pipeline initialization retries transient connection failures.
- Retry attempts are bounded by JOB_MAX_ATTEMPTS.
- RQ timeout failures are persisted in PostgreSQL.
- Redis and PostgreSQL integration tests run in GitHub Actions.

### Known Limitations

- AI execution is not automatically repeated after model calls begin,
  to avoid duplicate costs and side effects.
- Benchmark preparation retries transient failures before AI execution.
- Benchmark model execution is not automatically repeated.
- Windows SimpleWorker timeout detection may be delayed by blocking calls.
- Linux worker validation requires successful CI execution.
- Full concurrent execution testing remains pending.
- Final DevOps infrastructure compatibility requires confirmation.

### Dependencies

- OPS-03: Local development infrastructure.
- PostgreSQL.
- Redis.
- Python.
## BE-07 - AI Pipeline Orchestration

The backend design worker integrates with the AI pipeline
through the CorePipeline adapter.

### Execution flow

1. Create and queue a design run.
2. Analyze the user's request.
3. Persist clarification questions when required.
4. Resume execution after receiving user answers.
5. Generate and validate the SkillSpec.
6. Persist the SkillSpec version and completed status atomically.

### Reliability

- Persistent execution state and progress.
- Cumulative token and cost tracking.
- Pipeline budget enforcement.
- PostgreSQL advisory locks for concurrent execution.
- Serialized SkillSpec version allocation.
- Pipeline initialization retries and timeout handling.

### Integration testing

The integration tests exercise the AI pipeline using a fake
gateway without requiring paid model API calls.

### Integration status

Local verification: 215 tests passed, 1 skipped.

Pending:
- Align AI and backend Pydantic lockfile versions.
- Verify integration against the latest AI revision in CI.
- Verify RQ worker timeout while waiting for an advisory lock.

## BE-21: Public API Documentation

The API reference uses ReDoc and the versioned OpenAPI contract.

Preview locally:

    python3 -m http.server 8081 --bind 127.0.0.1 --directory backend/docs/api

Open http://localhost:8081.

After updating the API contract, synchronize the public copy:

    cp backend/contracts/openapi.v1.json backend/docs/api/openapi.json

ReDoc requires internet access to load its CDN bundle.
Production DEBUG settings remain unchanged.

Validation: 32 tests passed, zero failures.
Public hosting and deployment URL verification remain pending.

## BE-21: Public API Documentation

The API reference uses ReDoc and the versioned OpenAPI contract.

Preview locally:

    python3 -m http.server 8081 --bind 127.0.0.1 --directory backend/docs/api

Open http://localhost:8081.

After updating the API contract, synchronize the public copy:

    cp backend/contracts/openapi.v1.json backend/docs/api/openapi.json

ReDoc requires internet access to load its CDN bundle.
Production DEBUG settings remain unchanged.

Validation: 32 tests passed, zero failures.
Public hosting and deployment URL verification remain pending.

## BE-23: ChatGPT and Generic Markdown Compilers

The compilation API supports four target platforms:

- `claude_code`
- `codex`
- `chatgpt`
- `generic`

ChatGPT packages contain `INSTRUCTIONS.md` and `manifest.json`.
Generic Markdown packages contain `SKILL.md` and `manifest.json`.

Both formats use the shared SkillSpec validation, safety screening,
package validation, artifact persistence and ZIP download flow.

CLI compilation supports `--platform chatgpt` and
`--platform generic`. The install command extracts portable
packages into an existing local destination without overwriting files.

ChatGPT instructions require manual configuration in ChatGPT.
Generic Markdown packages require a compatible consumer.
Neither format provides automatic native agent activation.

Benchmark execution remains limited to Claude Code and Codex.

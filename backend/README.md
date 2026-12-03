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
- Mypy: 50 source files checked successfully.
- Pytest: 190 passed, 1 skipped, 2 warnings.
- Database migration upgrade and downgrade: passed.
- Real Redis retry test: passed.
- Real Redis failure callback test: passed.
- PostgreSQL failure handler integration: passed.
- Compilation subprocess execution: passed.
- Compilation timeout and retry lifecycle: passed.

### Known Limitations

- Automatic retries for AI design and benchmark execution
  are intentionally disabled to avoid duplicate AI costs.
- Full concurrent execution testing remains pending.
- Linux deployment validation remains pending.
- RQ compatibility with the final DevOps infrastructure
  requires confirmation.
- Redis callbacks and PostgreSQL failure persistence have
  been tested separately; full end-to-end callback
  integration remains pending.

### Dependencies

- OPS-03: Local development infrastructure.
- PostgreSQL.
- Redis.
- Python.
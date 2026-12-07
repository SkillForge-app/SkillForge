# BE-16: Tests and Coverage

## Scope

- Unit tests.
- PostgreSQL API integration tests.
- Redis worker integration tests.
- OpenAPI contract tests.
- Independent API and compiler coverage gates.

## Results

| Metric | Baseline | Final |
|---|---:|---:|
| API coverage | 81.45% | 92.90% |
| Compiler coverage | 92.75% | 97.28% |
| Passing tests | 400 | 464 |
| Failed tests | 0 | 0 |

- 64 additional test cases.
- Authentication coverage: 100%.
- Benchmark coverage: 100%.
- Design runs coverage: 100%.
- Package validator coverage: 100%.
- Ruff: passed.
- Mypy: passed across 70 source files.
- Coverage gate verification: all six cases passed.

## Coverage requirements

API and compiler coverage must independently reach 80%.
GitHub Actions rejects insufficient or missing section coverage.

## Running tests

Use the locked backend development environment.
Configure the dedicated PostgreSQL test database and Redis.

Set BE06_REDIS_INTEGRATION=1.
Set PACKAGE_STORAGE_ENABLED=false.

    uv sync --locked --project backend --group dev

From the repository root, using the backend environment:

    python -m pytest backend/tests -q -rs --cov=backend.app.api --cov=backend.app.compiler --cov-report=term-missing --cov-report=json:coverage-be16.json

    python backend/scripts/check_coverage.py coverage-be16.json

## Known limitations

- Six AI integration tests skipped due to missing AI dependencies.
- One symbolic link test skipped on Windows.
- One Linux RQ timeout test skipped on Windows.
- Seven deprecation warnings.
- OAuth provider calls are mocked.
- Line coverage does not guarantee full security or branch coverage.

## Integration status

Based on integration commit 40e89f3.
Revalidation is required after BE-11 through BE-15 merge.
GitHub Actions and pull request approval remain pending.

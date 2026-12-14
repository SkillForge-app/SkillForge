# BE-19: Concurrent Generation Load Testing

## Objective

Validate concurrent skill generation using Locust, including
authentication, project creation, design generation, compilation,
progress streaming and ZIP package download.

## Implementation

- Locust-based concurrent generation workload.
- Polling and SSE execution modes.
- Authenticated API requests.
- SSE event ordering and Last-Event-ID reconnection.
- Final progress snapshot validation.
- ZIP integrity and CLAUDE.md validation.
- HTTP and end-to-end flow measurements.
- Transport failure classification.
- Graceful shutdown handling.
- Explicit opt-in and loopback-only target restriction.

## Local Environment

- Windows development workstation.
- Intel Core i7-1255U.
- Approximately 16 GB RAM.
- Python 3.12.15.
- Locust 2.48.0.
- PostgreSQL isolated performance database.
- Dedicated Redis instance on port 6389.
- One design worker and one compilation worker.
- Fake AI pipeline and fake LLM gateway.
- Object storage disabled.
- API bound to 127.0.0.1:8019.

## Installation

From the repository root:

    uv sync --locked --project backend --group dev --group performance

The AI package must also be available to the backend for fake pipeline
execution. Follow the AI environment setup instructions.

## Safety Requirements

Before running load tests:

1. Use a dedicated disposable performance database.
2. Use a dedicated Redis instance.
3. Enable the fake AI pipeline and fake LLM gateway.
4. Disable external package storage for local testing.
5. Start the API and both workers using the isolated configuration.
6. Verify API health and database isolation.
7. Never use production data or paid AI providers.

The local target is restricted to http://127.0.0.1:8019.
This client-side restriction does not independently prove that the
server is using an isolated database or fake AI.

## Running Load Tests

PowerShell example from the repository root:

    $env:SKILLFORGE_LOAD_TEST = "1"
    $env:SKILLFORGE_LOAD_MODE = "polling"

    uv run --project backend --group performance locust `
        -f backend/performance/locustfile.py `
        --headless `
        --host http://127.0.0.1:8019 `
        --users 5 `
        --spawn-rate 1 `
        --run-time 180s `
        --stop-timeout 150 `
        --csv "$env:TEMP/skillforge-load" `
        --html "$env:TEMP/skillforge-load.html"

    $env:SKILLFORGE_LOAD_TEST = "0"

For SSE testing, set SKILLFORGE_LOAD_MODE to sse.

For reliable unattended execution on Windows, launch Locust with
redirected standard input and capture its exit code.

## Local Performance Results

Results collected on 2026-12-07.

| Scenario | Successful | Failed | E2E Mean | E2E P95 |
|---|---:|---:|---:|---:|
| Polling 1 user | 14 | 0 | 7.11s | 19.0s |
| Polling 5 users V1 | 53 | 5 | 13.20s | 45.0s |
| Polling 5 users V2 | 87 | 1 | 8.24s | 10.0s |
| Polling 5 users V3 | 96 | 0 | 7.43s | 9.3s |
| Polling 10 users | 173 | 0 | 15.47s | 19.0s |
| SSE 1 user | 19 | 0 | 4.39s | 6.77s |
| SSE 5 users | 105 | 0 | 6.61s | 7.8s |

An earlier one-user smoke test completed one generation but did not
maintain the requested load throughout the test.

Failed scenarios include failed samples in their latency statistics.

## Queue Performance

Measured using the latest 173 compilation jobs from the ten-user test.

| Metric | Mean | P95 |
|---|---:|---:|
| Queue waiting time | 12.210s | 15.680s |
| Execution time | 1.608s | 2.054s |
| Total job time | 13.817s | 17.430s |

Approximately 88.4% of mean job time was spent waiting in the queue.

The single compilation worker is the likely throughput bottleneck.
Worker scaling must be evaluated in the dedicated performance environment.

## SSE Validation

The five-user SSE test completed:

- 105 successful end-to-end generations.
- 210 SSE connections.
- 105 deliberate reconnection checks.
- 105 valid ZIP downloads.
- Zero recorded HTTP or generation failures.
- Zero recorded exceptions.

Progress events were compared against the final snapshot.

SSE HTTP response timing measures initial response availability,
not the complete stream duration. FLOW measurements track completion.

## Job Integrity

After the recorded local test campaign:

- 564 completed design runs.
- 564 completed compilations.
- 564 completed compilation jobs.
- All compilation jobs completed on their first attempt.
- Zero remaining queued design jobs.
- Healthy API.

These database counts do not imply that every client-side test succeeded.

## Failure Analysis

The first five-user test recorded five simultaneous transport failures.
The underlying transport cause was not conclusively established.

The second five-user test recorded one interrupted generation during
shutdown.

Transport diagnostics and shutdown handling were improved. Subsequent
recorded five-user and ten-user polling tests passed.

## Local Acceptance Checks

- No HTTP failures.
- No failed generation flows.
- No recorded user exceptions.
- Successful authentication for the requested users.
- Matching successful design, compilation and download counts.
- Valid ZIP packages.
- SSE reconnection and progress consistency.
- Healthy API and drained queues after the run.

These checks describe the historical local test campaign.

## Official BE-19 Acceptance Targets

Agreed with DevOps on 2026-12-12.

| Metric | Acceptance target |
|---|---|
| Concurrent users | 10 |
| Test duration | 300 seconds per mode |
| API response time (P95) | <= 500 ms |
| End-to-end generation (P95) | <= 30 seconds |
| Error rate | < 1% |
| SSE failure rate | 0% |
| Failed background jobs | 0 |
| AI backend | Fake AI |

Polling and SSE must be executed and assessed separately.
Both modes must meet all applicable acceptance targets.

The end-to-end latency target applies only to Fake AI and
measures queue and pipeline performance. It is not a live AI
latency commitment.

Synthetic FLOW measurements must not be counted as HTTP requests.
The previous 240-request threshold belongs to migration rehearsal
and is not a BE-19 acceptance criterion.

Official acceptance requires the full OPS-13 performance run
using the updated acceptance configuration from DevOps PR #116.

From the repository root, run the full profile:

    bash devops/perf/run.sh full

Polling and SSE must both be assessed against the agreed targets.

The client-side load-test restrictions must remain enabled.
The server-side load-test guard (APP_ENV=test), introduced in
Backend PR #105, must also remain enabled in the acceptance environment.

## Limitations

- Fake AI results do not represent live model latency or cost.
- Twenty-user testing was deferred due to limited available memory.
- Long-duration SSE heartbeat behavior was not exercised.
- Some request timeouts are not strict whole-flow deadlines.
- Polling and SSE comparisons may be affected by warm-up and system load.
- Synthetic FLOW events must not be counted as HTTP requests.
- The local AI dependency environment was not reproduced solely from
  the AI lockfile.
- Raw reports and temporary test data must not be committed.

## Approved BE-19 Acceptance Targets

Approved on December 13, 2026, in coordination with AI.

| Metric | Acceptance target |
|---|---|
| Concurrent users | 10 |
| Test duration | 5 minutes |
| API response time P95 | <= 500 ms |
| End-to-end generation P95 | <= 30 seconds |
| Error rate | < 1% |
| SSE failure rate | 0% |
| Failed background jobs | 0 |
| AI backend | Fake AI |

Polling and SSE must be tested and reported separately.

The end-to-end target applies only to Fake AI and measures
queue and pipeline execution. It is not a latency guarantee
for real AI providers.

The 240-second migration rehearsal metric is unrelated
to BE-19 performance acceptance.

Official acceptance remains pending execution and
verification in the OPS-13 performance environment.

Historical local test results are retained below and
must not be interpreted as official acceptance results.

## Dependency: OPS-13

DevOps must provide:

- Dedicated performance environment.
- Execution using the agreed target concurrency and test duration.
- Verification of the agreed latency and error-rate thresholds.
- Appropriate worker and infrastructure configuration.
- Safe target authorization and environment isolation.
- Resource monitoring during the acceptance test.

## Definition of Done

Local load testing and performance analysis have been completed.

Official BE-19 acceptance remains pending until the target load agreed
with DevOps is met in the OPS-13 performance environment.


## Final Safety Regression Smoke Test

After applying the loopback-only target restriction:

- Duration: 60 seconds.
- Concurrent users: 1.
- Successful generations: 11.
- Valid ZIP downloads: 11.
- SSE connections: 22.
- HTTP requests: 114.
- Synthetic flow measurements: 44.
- Recorded failures: 0.
- Recorded exceptions: 0.
- End-to-end mean: 3.87 seconds.
- End-to-end P95: 5.8 seconds.
- Locust exit code: 0.

## Performance Safety Unit Tests

Run the performance safety tests separately from the backend
integration suite.

PowerShell:

    $env:LOCUST_SKIP_MONKEY_PATCH = "1"
    uv run --project backend --group dev --group performance python -m pytest backend/performance/test_safety.py -q
    Remove-Item Env:LOCUST_SKIP_MONKEY_PATCH

Disabling monkey patching is intended only for mocked unit tests.
Do not disable monkey patching during actual Locust load tests.


## Final Backend Regression Results

- Backend tests: 653 passed.
- Performance safety tests: 5 passed.
- Subtests: 2 passed.
- Skipped tests: 9.
- Backend test warnings: 7.
- API coverage: 93.56% (625/668).
- Compiler coverage: 97.09% (334/344).
- Combined coverage: 95% (rounded).
- Both independent 80% coverage gates passed.
- Ruff passed.
- Mypy passed across 80 backend source files.
- Dependency lock validation passed.
- All 564 performance jobs remained completed after regression testing.

Regression testing used a separate test database, Redis instance,
and artifacts directory.

Skipped tests included six AI integration tests with unavailable
imports, two Windows symbolic-link tests, and one Linux-specific
RQ timeout test.

Linux CI and official OPS-13 acceptance remain pending.

## Load-test safety enforcement

Load testing must use an isolated local test environment.

Required environment variables for the API and AI worker:

- APP_ENV=test
- SKILLFORGE_PIPELINE=fake
- SKILLFORGE_LLM_BACKEND=fake

The API and Locust client also require:

- SKILLFORGE_LOAD_TEST=1

Safety controls:

- Locust accepts only the configured loopback test target.
- The client checks /internal/load-test-safety before registration.
- Locust marks subsequent requests with X-SkillForge-Load-Test.
- The API rejects marked requests with HTTP 503 when the
  required safety configuration is missing.
- Design jobs submitted in load-test mode carry load_test
  metadata in the queue.
- Workers validate fake-AI configuration before initializing
  the pipeline for marked jobs.
- Unsafe worker initialization is recorded as a failed run.

Use dedicated PostgreSQL and Redis test databases.
Never run this workload against production services.

The safety checks do not replace an end-to-end load test.
Fake-AI results must not be interpreted as live-model
performance or cost measurements.

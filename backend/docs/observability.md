# BE-18: Backend Observability

## Overview

The backend provides structured JSON logging, OpenTelemetry
distributed tracing, HTTP metrics, and background job metrics.

Supported job types:

- Design
- Compilation
- Benchmark

## Distributed tracing

Trace context is propagated from API requests to background jobs.

RQ jobs carry trace context in job metadata.

Compilation jobs persist trace context in the database and
propagate it to the compilation executor subprocess.

The compilation trace context migration is:

    be18_job_trace_context

## Configuration

| Variable | Description |
| --- | --- |
| OTEL_SERVICE_NAME | Service name; defaults to skillforge-backend |
| OTEL_EXPORTER_OTLP_TRACES_ENDPOINT | OTLP HTTP traces endpoint |
| APP_VERSION | Service version; defaults to 0.1.0 |

Example collector endpoint:

    http://otel-collector:4318/v1/traces

The hostname must match the actual DevOps deployment.

Without an exporter endpoint, spans are not exported
to an external tracing backend.

## HTTP metrics

Endpoint:

    GET /metrics

Metrics:

- http_requests_total
- http_request_duration_seconds

HTTP metrics use bounded method, route-template and status labels.

Request duration measures time until response headers,
not the full lifetime of streaming responses.

The endpoint must be restricted to internal monitoring
in production.

Multi-process API metric aggregation requires additional
deployment configuration.

## Background job metrics

The backend emits structured job execution events.

Metric definitions are provided in:

    backend/docs/observability-metrics.yaml

Available metrics:

- skillforge_backend_jobs_total
- skillforge_backend_job_duration_seconds
- skillforge_backend_job_cost_usd
- skillforge_backend_job_unknown_cost_total

Metrics count execution attempts rather than unique job IDs.

Retry, failure and timeout outcomes remain distinguishable.

The event filter prevents job_started and job_finished
events from being counted as additional executions.

## Cost accounting

Design cost is calculated from the difference between
persisted cumulative usage before and after execution.

Benchmark cost is obtained from AI usage totals.

Successful deterministic compilation reports zero model cost.

Unavailable costs are omitted and counted separately.

AI usage totals may represent partial reported costs.
The AI usage contract currently does not guarantee that
missing provider costs remain distinguishable from zero.

Reported costs must not be treated as billing-grade totals.

## Privacy and security

Structured logging uses allowlisted fields.

Prompts, tokens, passwords and raw exception messages
are not included in the new structured job events.

Existing application and third-party logging require
separate deployment-level privacy review.

Trace context is restricted to supported propagation fields.

## Failure handling

Exporter initialization and flush failures are handled
without intentionally interrupting application execution.

Metrics and structured logging failures are isolated
where supported by the instrumentation.

## OPS-10 integration

DevOps must include the backend metric definitions in the
monitoring exporter configuration.

The API metrics endpoint must be scraped by Prometheus.

The OTLP collector must receive backend traces and make
them available in the tracing dashboard.

Suggested dashboard panels:

- Job attempts by type and status
- Failed and timed-out attempts
- Retry attempts
- Job duration percentiles
- Reported model cost per execution
- Unknown cost rate
- HTTP request rate and latency

## Validation

Local validation includes:

- Trace parent propagation
- Real compilation subprocess trace propagation
- Structured log filtering
- Unknown cost handling
- Retry and timeout tracing
- Telemetry failure protection
- DevOps metrics aggregation
- Duplicate event protection
- Database migration upgrade and downgrade

## Acceptance status

Backend implementation and local integration testing
are separate from deployment acceptance.

Final BE-18 acceptance requires visible distributed
traces in the OPS-10 dashboard.

Production collector connectivity, dashboard visibility,
and integration with subsequent backend changes must
be verified before closing the task.

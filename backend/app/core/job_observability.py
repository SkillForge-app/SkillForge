from __future__ import annotations

import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass

from opentelemetry.trace import SpanKind, Status, StatusCode
from rq import get_current_job
from rq.timeouts import JobTimeoutException

from backend.app.core.job_platform import classify_platform
from backend.app.core.metrics import record_job_execution
from backend.app.core.structured_logging import log_event
from backend.app.core.trace_context import restore_trace_context
from backend.app.core.tracing import flush_tracing, get_tracer


@dataclass
class JobObservation:
    status: str = "skipped"
    cost_usd: float | None = None
    platform: str = "unknown"


def sanitize_trace_carrier(
    raw_carrier: object,
) -> dict[str, str]:
    if not isinstance(raw_carrier, dict):
        return {}

    return {
        key: value
        for key, value in raw_carrier.items()
        if key in {"traceparent", "tracestate"}
        and isinstance(value, str)
        and len(value) <= 512
    }


@contextmanager
def observe_job(
    job_type: str,
    run_id: str,
    carrier: Mapping[str, str] | None = None,
) -> Iterator[JobObservation]:
    observation = JobObservation()
    started = time.perf_counter()

    try:
        with restore_trace_context(
            sanitize_trace_carrier(dict(carrier or {}))
        ):
            tracer = get_tracer()

            with tracer.start_as_current_span(
                f"backend.job.{job_type}",
                kind=SpanKind.CONSUMER,
                record_exception=False,
                set_status_on_exception=False,
            ) as span:
                span.set_attribute("job.type", job_type)

                log_event(
                    "job_started",
                    job_type=job_type,
                    job_id=run_id,
                    status="running",
                )

                try:
                    yield observation

                except (JobTimeoutException, TimeoutError):
                    observation.status = "timeout"
                    raise

                except Exception:
                    observation.status = "failed"
                    raise

                finally:
                    duration = time.perf_counter() - started

                    platform = (
                        observation.platform
                        if observation.platform == "multi"
                        else classify_platform(observation.platform)
                    )

                    span.set_attribute("job.platform", platform)

                    span.set_attribute(
                        "job.status",
                        observation.status,
                    )

                    if observation.status in {
                        "failed",
                        "timeout",
                        "retry_later",
                    }:
                        span.set_status(
                            Status(StatusCode.ERROR)
                        )

                    if observation.cost_usd is not None:
                        span.set_attribute(
                            "job.cost_usd",
                            observation.cost_usd,
                        )

                    try:
                        record_job_execution(
                            job_type,
                            observation.status,
                            duration,
                            observation.cost_usd,
                            platform=platform,
                        )
                    except Exception:
                        log_event(
                            "backend_event",
                            job_type=job_type,
                        )

                    log_event(
                        "job_finished",
                        job_type=job_type,
                        job_id=run_id,
                        status=observation.status,
                        duration_seconds=duration,
                        platform=platform,
                    )

    finally:
        flush_tracing()


@contextmanager
def observe_queue_job(
    job_type: str,
    run_id: str,
) -> Iterator[JobObservation]:
    job = get_current_job()

    raw_carrier = (
        job.meta.get("trace_context")
        if job is not None
        else None
    )

    with observe_job(
        job_type,
        run_id,
        sanitize_trace_carrier(raw_carrier),
    ) as observation:
        yield observation

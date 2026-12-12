import json
import logging
from uuid import uuid4

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from backend.app.core import job_observability
from backend.app.core.job_cost import calculate_job_cost, read_usage_cost
from backend.app.core.structured_logging import StructuredFormatter
from backend.app.core.trace_context import capture_trace_context


@pytest.fixture
def tracing(monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    tracer = provider.get_tracer("test.observability")

    monkeypatch.setattr(
        job_observability,
        "get_tracer",
        lambda: tracer,
    )

    monkeypatch.setattr(
        job_observability,
        "flush_tracing",
        lambda: None,
    )

    yield tracer, exporter

    provider.shutdown()


@pytest.mark.parametrize(
    "job_type",
    ["design", "benchmark", "compilation"],
)
def test_job_trace_parent_propagation(tracing, job_type):
    tracer, exporter = tracing

    with tracer.start_as_current_span("api.request"):
        carrier = capture_trace_context()

    with job_observability.observe_job(
        job_type,
        str(uuid4()),
        carrier,
    ) as observation:
        observation.status = "completed"
        observation.cost_usd = 0.025

    spans = exporter.get_finished_spans()

    parent = next(
        span for span in spans
        if span.name == "api.request"
    )

    child = next(
        span for span in spans
        if span.name == f"backend.job.{job_type}"
    )

    assert child.context.trace_id == parent.context.trace_id
    assert child.parent.span_id == parent.context.span_id
    assert child.attributes["job.status"] == "completed"
    assert child.attributes["job.cost_usd"] == 0.025


def test_job_failure_is_recorded(tracing):
    _, exporter = tracing

    with pytest.raises(RuntimeError):
        with job_observability.observe_job(
            "design",
            str(uuid4()),
        ):
            raise RuntimeError("PRIVATE_SECRET")

    span = exporter.get_finished_spans()[0]

    assert span.attributes["job.status"] == "failed"
    assert span.status.status_code.name == "ERROR"
    assert not span.events
    assert "PRIVATE_SECRET" not in str(span.attributes)


def test_job_timeout_is_recorded(tracing):
    _, exporter = tracing

    with pytest.raises(TimeoutError):
        with job_observability.observe_job(
            "compilation",
            str(uuid4()),
        ):
            raise TimeoutError()

    span = exporter.get_finished_spans()[0]

    assert span.attributes["job.status"] == "timeout"
    assert span.status.status_code.name == "ERROR"


def test_unknown_cost_is_not_reported_as_zero(tracing):
    _, exporter = tracing

    with job_observability.observe_job(
        "benchmark",
        str(uuid4()),
    ) as observation:
        observation.status = "completed"

    span = exporter.get_finished_spans()[0]

    assert "job.cost_usd" not in span.attributes


@pytest.mark.parametrize(
    "value",
    [None, True, False, -1, "1.5", float("nan"), float("inf")],
)
def test_invalid_usage_cost(value):
    assert read_usage_cost({"cost_usd": value}) is None


def test_usage_cost_delta():
    assert calculate_job_cost(0.1, 0.15) == pytest.approx(0.05)
    assert calculate_job_cost(0.1, 0.1) == 0.0
    assert calculate_job_cost(None, 0.1) is None
    assert calculate_job_cost(0.2, 0.1) is None


def test_trace_carrier_filtering():
    carrier = job_observability.sanitize_trace_carrier({
        "traceparent": "test-parent",
        "password": "PRIVATE_SECRET",
        "authorization": "PRIVATE_TOKEN",
        "tracestate": "x" * 513,
    })

    assert carrier == {"traceparent": "test-parent"}


def test_structured_log_filters_sensitive_data():
    record = logging.LogRecord(
        name="skillforge.backend",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="PRIVATE_MESSAGE",
        args=(),
        exc_info=None,
    )

    record.event_name = "job_execution"

    record.event_fields = {
        "job_type": "design",
        "status": "completed",
        "duration_seconds": 1.5,
        "cost_usd": 0.025,
        "password": "PRIVATE_PASSWORD",
        "token": "PRIVATE_TOKEN",
        "prompt": "PRIVATE_PROMPT",
    }

    result = StructuredFormatter().format(record)
    payload = json.loads(result)

    assert payload["record_type"] == "BackendJobExecution"
    assert payload["record"]["event"] == "job_execution"
    assert payload["record"]["job_type"] == "design"
    assert payload["record"]["cost_usd"] == 0.025
    assert "PRIVATE" not in result


def test_metrics_failure_does_not_break_job(
    tracing,
    monkeypatch,
):
    def broken_metrics(*args, **kwargs):
        raise RuntimeError("Metrics unavailable")

    monkeypatch.setattr(
        job_observability,
        "record_job_execution",
        broken_metrics,
    )

    with job_observability.observe_job(
        "design",
        str(uuid4()),
    ) as observation:
        observation.status = "completed"

    assert observation.status == "completed"


def test_metrics_failure_preserves_original_error(
    tracing,
    monkeypatch,
):
    def broken_metrics(*args, **kwargs):
        raise RuntimeError("Metrics unavailable")

    monkeypatch.setattr(
        job_observability,
        "record_job_execution",
        broken_metrics,
    )

    with pytest.raises(ValueError, match="Original job error"):
        with job_observability.observe_job(
            "benchmark",
            str(uuid4()),
        ):
            raise ValueError("Original job error")


def test_logging_failure_does_not_break_execution(monkeypatch):
    from backend.app.core import structured_logging

    def broken_logger():
        raise RuntimeError("Logger unavailable")

    monkeypatch.setattr(
        structured_logging,
        "configure_structured_logging",
        broken_logger,
    )

    structured_logging.log_event(
        "job_finished",
        job_type="compilation",
    )


def test_tracing_initialization_failure(monkeypatch):
    from backend.app.core import tracing as tracing_module

    def broken_tracing():
        raise RuntimeError("Tracing unavailable")

    monkeypatch.setattr(
        tracing_module,
        "configure_tracing",
        broken_tracing,
    )

    tracer = tracing_module.get_tracer()

    with tracer.start_as_current_span("fallback") as span:
        assert not span.is_recording()


def test_retry_later_is_recorded_as_failure(tracing):
    _, exporter = tracing

    with job_observability.observe_job(
        "compilation",
        str(uuid4()),
    ) as observation:
        observation.status = "retry_later"

    span = exporter.get_finished_spans()[0]

    assert span.attributes["job.status"] == "retry_later"
    assert span.status.status_code.name == "ERROR"


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        ("claude_code", "claude_code"),
        ("codex", "codex"),
        ("multi", "multi"),
        ("unknown", "unknown"),
        ("PRIVATE_PLATFORM", "unknown"),
    ],
)
def test_job_platform_telemetry(
    tracing, monkeypatch, platform, expected
):
    _, exporter = tracing
    records = []

    monkeypatch.setattr(
        job_observability,
        "record_job_execution",
        lambda *args, **kwargs: records.append(kwargs),
    )

    with job_observability.observe_job(
        "design",
        str(uuid4()),
    ) as observation:
        observation.platform = platform
        observation.status = "completed"

    span = exporter.get_finished_spans()[0]

    assert span.attributes["job.platform"] == expected
    assert records[0]["platform"] == expected
    assert "PRIVATE_PLATFORM" not in str(span.attributes)

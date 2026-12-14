from unittest.mock import patch

from opentelemetry.trace import NoOpTracer

from backend.app.core import tracing


def test_tracing_disabled_by_default(monkeypatch):
    monkeypatch.delenv("OTEL_ENABLED", raising=False)
    monkeypatch.delenv("OTEL_SDK_DISABLED", raising=False)

    assert tracing.tracing_enabled() is False
    assert tracing.configure_tracing() is None
    assert isinstance(tracing.get_tracer(), NoOpTracer)


def test_tracing_explicitly_enabled(monkeypatch):
    monkeypatch.setenv("OTEL_ENABLED", "true")
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")

    assert tracing.tracing_enabled() is True


def test_sdk_disabled_overrides_enabled(monkeypatch):
    monkeypatch.setenv("OTEL_ENABLED", "true")
    monkeypatch.setenv("OTEL_SDK_DISABLED", "true")

    assert tracing.tracing_enabled() is False


def test_console_exporter_without_collector(monkeypatch):
    monkeypatch.setenv("OTEL_ENABLED", "true")
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    monkeypatch.delenv(
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
        raising=False,
    )
    monkeypatch.delenv("OTEL_TRACES_EXPORTER", raising=False)
    monkeypatch.setattr(tracing, "_provider", None)
    monkeypatch.setattr(tracing, "_provider_pid", None)

    with (
        patch.object(tracing, "TracerProvider") as provider,
        patch.object(tracing, "ConsoleSpanExporter") as exporter,
        patch.object(tracing, "BatchSpanProcessor"),
    ):
        tracing.configure_tracing()

        exporter.assert_called_once()
        provider.return_value.add_span_processor.assert_called_once()


def test_otlp_exporter(monkeypatch):
    endpoint = "http://localhost:4318/v1/traces"

    monkeypatch.setenv("OTEL_ENABLED", "true")
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "otlp")
    monkeypatch.setenv(
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
        endpoint,
    )
    monkeypatch.setattr(tracing, "_provider", None)
    monkeypatch.setattr(tracing, "_provider_pid", None)

    with (
        patch.object(tracing, "TracerProvider"),
        patch.object(tracing, "OTLPSpanExporter") as exporter,
        patch.object(tracing, "BatchSpanProcessor"),
    ):
        tracing.configure_tracing()

        exporter.assert_called_once_with(
            endpoint=endpoint,
            timeout=5,
        )

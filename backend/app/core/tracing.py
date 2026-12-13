from __future__ import annotations

import logging
import os
from threading import Lock

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
)


logger = logging.getLogger(__name__)

_lock = Lock()
_provider: TracerProvider | None = None
_provider_pid: int | None = None


def tracing_enabled() -> bool:
    disabled = os.getenv(
        "OTEL_SDK_DISABLED", "false"
    ).strip().lower() == "true"

    enabled = os.getenv(
        "OTEL_ENABLED", "false"
    ).strip().lower() in {"true", "1", "yes"}

    return enabled and not disabled


def _reset_after_fork() -> None:
    global _lock, _provider, _provider_pid

    _lock = Lock()
    _provider = None
    _provider_pid = None


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_after_fork)


def configure_tracing() -> TracerProvider | None:
    global _provider, _provider_pid

    if not tracing_enabled():
        return None

    pid = os.getpid()

    with _lock:
        if _provider is not None and _provider_pid == pid:
            return _provider

        resource = Resource.create({
            "service.name": os.getenv(
                "OTEL_SERVICE_NAME",
                "skillforge-backend",
            ),
            "service.version": os.getenv(
                "APP_VERSION",
                "0.1.0",
            ),
        })

        provider = TracerProvider(resource=resource)

        endpoint = os.getenv(
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
            "",
        ).strip()

        exporter_name = os.getenv(
            "OTEL_TRACES_EXPORTER",
            "otlp" if endpoint else "console",
        ).strip().lower()

        try:
            if exporter_name == "console":
                provider.add_span_processor(
                    BatchSpanProcessor(
                        ConsoleSpanExporter()
                    )
                )
            elif exporter_name == "otlp":
                if not endpoint:
                    raise ValueError(
                        "OTLP endpoint is required"
                    )

                provider.add_span_processor(
                    BatchSpanProcessor(
                        OTLPSpanExporter(
                            endpoint=endpoint,
                            timeout=5,
                        )
                    )
                )
            elif exporter_name != "none":
                raise ValueError("Unsupported trace exporter")

        except Exception:
            logger.warning(
                "Trace exporter initialization failed"
            )

        _provider = provider
        _provider_pid = pid

        return provider


def get_tracer() -> trace.Tracer:
    try:
        provider = configure_tracing()

        if provider is None:
            return trace.NoOpTracer()

        return provider.get_tracer(
            "skillforge.backend"
        )
    except Exception:
        logger.warning("Tracing unavailable")
        return trace.NoOpTracer()


def flush_tracing() -> bool:
    if _provider is None or _provider_pid != os.getpid():
        return True

    try:
        return _provider.force_flush(
            timeout_millis=5000,
        )
    except Exception:
        logger.warning("Trace flush failed")
        return False

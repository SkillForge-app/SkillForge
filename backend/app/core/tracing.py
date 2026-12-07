from __future__ import annotations

import logging
import os
from threading import Lock

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


logger = logging.getLogger(__name__)

_lock = Lock()
_provider: TracerProvider | None = None
_provider_pid: int | None = None


def _reset_after_fork() -> None:
    global _lock, _provider, _provider_pid

    _lock = Lock()
    _provider = None
    _provider_pid = None


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_after_fork)


def configure_tracing() -> TracerProvider:
    global _provider, _provider_pid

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

        if endpoint:
            try:
                provider.add_span_processor(
                    BatchSpanProcessor(
                        OTLPSpanExporter(
                            endpoint=endpoint,
                            timeout=5,
                        )
                    )
                )
            except Exception:
                logger.warning(
                    "Trace exporter initialization failed"
                )

        _provider = provider
        _provider_pid = pid

        return provider


def get_tracer() -> trace.Tracer:
    try:
        return configure_tracing().get_tracer(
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

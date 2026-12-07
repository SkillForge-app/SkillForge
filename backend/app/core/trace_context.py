from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager

from opentelemetry import context
from opentelemetry.trace.propagation.tracecontext import (
    TraceContextTextMapPropagator,
)


_PROPAGATOR = TraceContextTextMapPropagator()


def capture_trace_context() -> dict[str, str]:
    carrier: dict[str, str] = {}

    _PROPAGATOR.inject(carrier)

    return carrier


@contextmanager
def restore_trace_context(
    carrier: Mapping[str, str] | None,
) -> Iterator[None]:
    safe_carrier = {
        key: value
        for key, value in (carrier or {}).items()
        if key in {"traceparent", "tracestate"}
    }

    extracted = _PROPAGATOR.extract(
        safe_carrier,
        context=context.Context(),
    )

    token = context.attach(extracted)

    try:
        yield
    finally:
        context.detach(token)

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable

from fastapi import Request
from opentelemetry.trace import SpanKind, Status, StatusCode
from starlette.responses import Response

from backend.app.core.api_metrics import record_http_request
from backend.app.core.structured_logging import log_event
from backend.app.core.tracing import get_tracer


async def observe_request(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    if request.url.path == "/metrics":
        return await call_next(request)

    started = time.perf_counter()
    method = request.method

    if method not in {
        "GET", "POST", "PUT", "PATCH",
        "DELETE", "HEAD", "OPTIONS",
    }:
        method = "OTHER"

    tracer = get_tracer()

    with tracer.start_as_current_span(
        "backend.http.request",
        kind=SpanKind.SERVER,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        span.set_attribute("http.request.method", method)

        status_code = 500

        try:
            response = await call_next(request)
            status_code = response.status_code

            return response

        except Exception:
            span.set_status(Status(StatusCode.ERROR))
            raise

        finally:
            duration = time.perf_counter() - started

            route = request.scope.get("route")
            template = getattr(route, "path", None)

            if isinstance(template, str):
                span.set_attribute("http.route", template)
                span.update_name(f"{method} {template}")

                try:
                    record_http_request(
                        method,
                        template,
                        status_code,
                        duration,
                    )
                except Exception:
                    log_event("backend_event")

            span.set_attribute(
                "http.response.status_code",
                status_code,
            )

            if status_code >= 500:
                span.set_status(Status(StatusCode.ERROR))

            log_event(
                "http_request",
                method=method,
                status_code=status_code,
                duration_seconds=duration,
            )

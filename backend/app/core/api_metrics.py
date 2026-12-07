from __future__ import annotations

import math

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Histogram,
    generate_latest,
)
from starlette.responses import Response


HTTP_REQUESTS = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["method", "handler", "status"],
)

HTTP_REQUEST_DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration until response headers",
    ["method", "handler"],
    buckets=(
        0.005,
        0.01,
        0.025,
        0.05,
        0.1,
        0.25,
        0.5,
        1.0,
        2.5,
        5.0,
        10.0,
        30.0,
        60.0,
    ),
)


def record_http_request(
    method: str,
    route: str,
    status_code: int,
    duration_seconds: float,
) -> None:
    if not math.isfinite(duration_seconds):
        return

    if duration_seconds < 0:
        return

    if not 100 <= status_code <= 599:
        return

    status_group = f"{status_code // 100}xx"

    HTTP_REQUESTS.labels(
        method=method,
        handler=route,
        status=status_group,
    ).inc()

    HTTP_REQUEST_DURATION.labels(
        method=method,
        handler=route,
    ).observe(duration_seconds)


def metrics_response() -> Response:
    return Response(
        content=generate_latest(),
        headers={
            "Content-Type": CONTENT_TYPE_LATEST,
            "Cache-Control": "no-store",
        },
    )

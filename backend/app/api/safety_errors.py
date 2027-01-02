"""P0-1: a safety rejection's 422 body says why, in a machine-readable way.

Body: {"detail": <unchanged>, "error_code": "request_blocked" | "spec_rejected",
"category": <harm category or null>}. The change is additive: `detail` keeps its
old value, so clients that read only `detail` are unaffected. Rejections that are
not safety blocks (budget, provider errors) keep FastAPI's default body.
"""

from typing import cast

from fastapi import HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import JSONResponse, Response

from backend.app.pipeline.safety_adapter import ScreeningRejected


async def screening_rejected_handler(
    request: Request,
    exc: Exception,
) -> Response:
    if isinstance(exc, ScreeningRejected) and exc.error_code is not None:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "detail": exc.detail,
                "error_code": exc.error_code,
                "category": exc.category,
            },
            headers=exc.headers,
        )

    return await http_exception_handler(request, cast(HTTPException, exc))

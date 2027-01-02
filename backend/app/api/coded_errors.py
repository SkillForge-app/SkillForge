"""An HTTP error whose body carries a machine-readable `error_code`.

Body: {"detail": <English text for logs>, "error_code": <code>}. Headers such as
Retry-After pass through. As with the P0-1 safety errors, the change is
additive: clients that read only `detail` are unaffected.

Codes: CodedErrorCode in backend/app/schemas/common.py.
"""

from typing import cast

from fastapi import HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import JSONResponse, Response

from backend.app.schemas.common import CodedErrorCode as ErrorCode


class CodedHTTPException(HTTPException):
    def __init__(
        self,
        status_code: int,
        detail: str,
        error_code: ErrorCode,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(status_code=status_code, detail=detail, headers=headers)
        self.error_code: ErrorCode = error_code


async def coded_http_exception_handler(
    request: Request,
    exc: Exception,
) -> Response:
    if isinstance(exc, CodedHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "error_code": exc.error_code},
            headers=exc.headers,
        )

    return await http_exception_handler(request, cast(HTTPException, exc))

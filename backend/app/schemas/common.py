from typing import Any, Literal

from pydantic import BaseModel, Field

from backend.app.schemas.safety import (
    CATEGORY_DESCRIPTION,
    ERROR_CODE_DESCRIPTION,
    HarmCategory,
    SafetyErrorCode,
)


class ErrorResponse(BaseModel):
    detail: str
    error_code: SafetyErrorCode | None = Field(
        default=None, description=ERROR_CODE_DESCRIPTION
    )
    category: HarmCategory | None = Field(
        default=None, description=CATEGORY_DESCRIPTION
    )


# P1-1, P2-6: error codes of rate limits, account and project deletes
# (backend/app/api/coded_errors.py).
CodedErrorCode = Literal[
    "rate_limited",
    "auth_limiter_unavailable",
    "password_incorrect",
    "confirmation_mismatch",
    "project_busy",
    "last_admin",
    "cannot_change_own_role",
    "last_admin_required",
]

CODED_ERROR_DESCRIPTION = (
    "rate_limited: too many attempts, wait Retry-After seconds. "
    "auth_limiter_unavailable: the limit service is down (503), sign-in is refused. "
    "password_incorrect: the confirmation password is wrong. "
    "confirmation_mismatch: the typed email is not the account's. "
    "project_busy: work is queued or running. "
    "last_admin: the only administrator cannot delete the account. "
    "cannot_change_own_role: an administrator cannot change their own role. "
    "last_admin_required: the role change would leave no active administrator."
)


class CodedErrorResponse(BaseModel):
    detail: str
    error_code: CodedErrorCode = Field(description=CODED_ERROR_DESCRIPTION)


class ValidationErrorResponse(BaseModel):
    detail: str | list[dict[str, Any]]

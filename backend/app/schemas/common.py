from typing import Any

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


class ValidationErrorResponse(BaseModel):
    detail: str | list[dict[str, Any]]

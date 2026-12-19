"""Administrative retention hold schemas."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class RetentionHoldRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    retention_hold: bool = Field(strict=True)
    retention_hold_reason: str | None = Field(
        default=None,
        max_length=1000,
    )


class RetentionHoldResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    retention_hold: bool
    retention_hold_reason: str | None

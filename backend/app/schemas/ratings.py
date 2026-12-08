from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RatingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: int = Field(ge=1, le=5, strict=True)
    feedback: str | None = Field(default=None, max_length=2000)


class RatingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: int | None = Field(default=None, ge=1, le=5, strict=True)
    feedback: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_update(self) -> "RatingUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field is required")

        if "score" in self.model_fields_set and self.score is None:
            raise ValueError("Score cannot be null")

        return self


class RatingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    skill_version_id: UUID
    score: int
    feedback: str | None
    created_at: datetime


class RatingSummary(BaseModel):
    skill_version_id: UUID
    rating_count: int
    average_score: float | None

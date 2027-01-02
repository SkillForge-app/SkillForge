import json
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.spec.models import SkillSpec


class RegistrySpecPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spec: SkillSpec

    @field_validator("spec", mode="before")
    @classmethod
    def parse_spec(cls, value: Any) -> SkillSpec:
        if isinstance(value, SkillSpec):
            return value

        return SkillSpec.model_validate_json(
            json.dumps(value)
        )


class SkillCreate(RegistrySpecPayload):
    pass


class SkillVersionCreate(RegistrySpecPayload):
    pass


class SkillResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    # P2-6: null once the author deleted the account (author_deleted is true).
    user_id: UUID | None
    author_deleted: bool = Field(
        default=False,
        description="The author deleted the account; the skill stays in the registry.",
    )
    name: str
    description: str | None
    is_public: bool
    created_at: datetime


class SkillVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    skill_id: UUID
    version_number: int
    spec_data: dict[str, object]
    created_at: datetime


class SkillTakedownRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()

        if not value or len(value) > 1000:
            raise ValueError(
                "Reason must contain 1 to 1000 characters"
            )

        return value


class SkillModerationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    is_public: bool
    taken_down_at: datetime | None
    taken_down_by: UUID | None
    takedown_reason: str | None

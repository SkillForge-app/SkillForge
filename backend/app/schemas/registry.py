import json
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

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
    user_id: UUID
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

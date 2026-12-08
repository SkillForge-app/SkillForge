"""BE-14: Versioned moderation ledger contract."""

from datetime import datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)


SHA256 = Annotated[
    str,
    StringConstraints(
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-f]{64}$",
    ),
]


class TakedownLedgerEvent(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
    )

    schema_version: Literal[1] = 1
    event_id: UUID
    action: Literal["takedown"] = "takedown"
    skill_id: UUID

    spec_fingerprints: tuple[SHA256, ...]
    package_checksums: tuple[SHA256, ...]

    admin_id: UUID
    reason: str = Field(
        min_length=1,
        max_length=1000,
    )

    created_at: datetime

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Reason cannot be empty")

        return value

    @field_validator(
        "spec_fingerprints",
        "package_checksums",
    )
    @classmethod
    def validate_hashes(
        cls,
        value: tuple[str, ...],
    ) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("Duplicate SHA256 values")

        return tuple(sorted(value))

    @field_validator("created_at")
    @classmethod
    def validate_timestamp(
        cls,
        value: datetime,
    ) -> datetime:
        if value.utcoffset() != timedelta(0):
            raise ValueError("UTC timestamp required")

        return value

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.schemas.evaluation_results import (
    OptimizationResult,
    OptimizationSummary,
    RunStatus,
)

OptimizationStatus = RunStatus


class OptimizationRunCreate(BaseModel):
    """Request to start a skill optimization."""

    model_config = ConfigDict(extra="forbid")

    spec_version_id: UUID
    evaluation_run_id: UUID


class OptimizationRunResponse(BaseModel):
    """Optimization job status and results."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    spec_version_id: UUID
    evaluation_run_id: UUID

    best_spec_version_id: UUID | None = Field(
        default=None,
        description="Null in fake mode. Automatic promotion is disabled.",
    )

    status: OptimizationStatus

    config: dict[str, Any] = Field(default_factory=dict)
    result_data: OptimizationResult | None = None
    summary: OptimizationSummary | None = None
    usage: dict[str, Any] = Field(default_factory=dict)

    error_message: str | None = None

    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime

    @field_validator("summary", mode="before")
    @classmethod
    def normalize_empty_summary(cls, value: Any) -> Any:
        return None if value == {} else value

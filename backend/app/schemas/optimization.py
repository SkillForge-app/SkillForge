from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

OptimizationStatus = Literal[
    "queued",
    "running",
    "completed",
    "failed",
    "cancelled",
]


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
    best_spec_version_id: UUID | None = None

    status: OptimizationStatus

    config: dict[str, Any] = Field(default_factory=dict)
    result_data: dict[str, Any] | None = None
    summary: dict[str, Any] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)

    error_message: str | None = None

    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime

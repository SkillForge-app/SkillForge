from datetime import datetime
from uuid import UUID
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from backend.app.schemas.benchmark import BenchmarkRunCreate
from backend.app.schemas.evaluation_results import (
    EvaluationReport,
    RunStatus,
)


class EvaluationRunCreate(BenchmarkRunCreate):
    """Request to start a skill evaluation."""


class EvaluationRunResponse(BaseModel):
    """Evaluation run status and typed AI-16 results."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    experiment_id: UUID | None
    spec_version_id: UUID | None
    repository_id: UUID | None
    platform: str | None
    instructions_hash: str | None

    status: RunStatus

    split: str | None
    live: bool
    config: dict

    report_data: EvaluationReport | None
    report_available: bool = False

    @model_validator(mode="before")
    @classmethod
    def normalize_report(cls, value: Any) -> Any:
        if isinstance(value, dict):
            data = dict(value)
        else:
            data = {
                name: getattr(value, name)
                for name in cls.model_fields
                if hasattr(value, name)
            }

        report = data.get("report_data")

        if report is None:
            data["report_available"] = False
            return data

        try:
            data["report_data"] = EvaluationReport.model_validate(report)
            data["report_available"] = True
        except ValidationError:
            data["report_data"] = None
            data["report_available"] = False

        return data


    summary: dict
    usage: dict
    gates: dict

    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class EvaluationTaskResponse(BaseModel):
    """Benchmark task metadata available to authenticated users."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    task_type: str
    description: str | None
    dataset_version: str | None

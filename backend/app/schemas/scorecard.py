from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator


class ScorecardMetricCreate(BaseModel):
    metric_name: str = Field(min_length=1, max_length=255)
    metric_value: FiniteFloat
    details: dict[str, Any] = Field(default_factory=dict)


class ScorecardCreate(BaseModel):
    metrics: list[ScorecardMetricCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_metric_names(self):
        names = [metric.metric_name for metric in self.metrics]

        if len(names) != len(set(names)):
            raise ValueError("Metric names must be unique within a scorecard.")

        return self


class ScorecardMetricResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    metric_name: str
    metric_value: float
    details: dict[str, Any]
    created_at: datetime


class ScorecardResponse(BaseModel):
    run_id: UUID
    task_id: UUID
    spec_version_id: UUID | None
    repository_id: UUID | None
    platform: str | None
    status: str
    created_at: datetime
    metrics: list[ScorecardMetricResponse]


class ScorecardListResponse(BaseModel):
    items: list[ScorecardResponse]
    total: int
    limit: int
    offset: int
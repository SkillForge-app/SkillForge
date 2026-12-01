from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class BenchmarkTaskCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    task_type: str = Field(min_length=1, max_length=100)
    description: str | None = None
    dataset_version: str | None = Field(default=None, max_length=255)
    config: dict = Field(default_factory=dict)


class BenchmarkTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    task_type: str
    description: str | None
    dataset_version: str | None
    config: dict
    created_at: datetime
    updated_at: datetime


class BenchmarkRunCreate(BaseModel):
    task_id: UUID
    spec_version_id: UUID
    repository_id: UUID | None = None
    platform: Literal["claude_code", "codex"]
    experiment_id: UUID | None = None
    split: str | None = Field(default=None, max_length=100)
    live: bool = False
    config: dict = Field(default_factory=dict)


class BenchmarkRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    experiment_id: UUID | None
    spec_version_id: UUID | None
    repository_id: UUID | None
    platform: str | None
    instructions_hash: str | None
    status: str
    split: str | None
    live: bool
    config: dict
    report_data: dict | None
    summary: dict
    usage: dict
    gates: dict
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime

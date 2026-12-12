from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


RunStatus = Literal[
    "queued",
    "running",
    "completed",
    "failed",
    "cancelled",
]

HarnessStatus = Literal[
    "completed",
    "completed_with_errors",
    "failed",
]

CalibrationStatus = Literal[
    "not_calibrated",
    "passed",
    "failed",
]

ComparisonStatus = Literal[
    "evidence_ready",
    "raw_metrics_only",
]


class ResultModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvaluationUsage(ResultModel):
    calls: int = Field(ge=0)
    errors: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost_usd: float = Field(ge=0)


class ArmMetrics(ResultModel):
    rubric_items: int = Field(ge=0)
    passed: int = Field(ge=0)
    pass_rate: float | None = Field(ge=0, le=1)
    critical_items: int = Field(ge=0)
    critical_passed: int = Field(ge=0)
    critical_pass_rate: float | None = Field(ge=0, le=1)


class BenchmarkMetrics(ResultModel):
    n: int = Field(ge=0)
    completed: int = Field(ge=0)
    with_skill: ArmMetrics
    without_skill: ArmMetrics
    uplift: float | None = Field(ge=-1, le=1)
    errors: dict[str, int]


class CalibrationResult(ResultModel):
    n: int = Field(ge=0)
    matches: int = Field(ge=0)
    agreement: float | None = Field(ge=0, le=1)
    threshold: float = Field(ge=0, le=1)
    passed: bool
    reason: str | None
    cohen_kappa: float | None = Field(ge=-1, le=1)
    status: CalibrationStatus


class EvaluationReport(ResultModel):
    report_type: Literal["benchmark"]
    status: HarnessStatus
    created: datetime
    live: bool
    dataset: str
    dataset_version: str
    dataset_sha256: str
    skill: str
    skill_instructions_sha256: str
    review_status: str
    prompts: dict[str, int]
    models: dict[str, str]
    metrics: BenchmarkMetrics
    calibration: CalibrationResult
    usage: EvaluationUsage

    report_sha256: str | None = None
    instructions_hash: str | None = None
    platform: Literal["claude_code", "codex"] | None = None


class RateComparison(ResultModel):
    baseline: float = Field(ge=0, le=1)
    candidate: float = Field(ge=0, le=1)
    delta: float = Field(ge=-1, le=1)


class ComparisonRates(ResultModel):
    with_skill_pass_rate: RateComparison
    with_skill_critical_pass_rate: RateComparison
    without_skill_pass_rate: RateComparison
    without_skill_critical_pass_rate: RateComparison


class OptimizationComparison(ResultModel):
    report_type: Literal["optimizer_comparison"]
    status: ComparisonStatus
    dataset: str
    dataset_version: str
    dataset_sha256: str
    skill: str
    prompt_count: int = Field(ge=1)
    prompt_versions: dict[str, int]
    models: dict[str, str]
    baseline_instructions_sha256: str
    candidate_instructions_sha256: str
    judge_calibration: Literal["missing", "not_calibrated", "passed", "failed"]
    rates: ComparisonRates
    interpretation: str


class OptimizationCandidate(ResultModel):
    priority_rank: int = Field(ge=1)
    area: str
    spec_data: dict[str, Any]
    screening_usage: dict[str, Any]
    report: EvaluationReport
    comparison: OptimizationComparison


class OptimizationResult(ResultModel):
    candidates: list[OptimizationCandidate]
    baseline_evaluation_id: str


class OptimizationSummary(ResultModel):
    candidate_count: int = Field(ge=0, le=3)
    mode: Literal["fake"]
    decision: Literal["baseline_retained"]
    promotion_allowed: Literal[False]

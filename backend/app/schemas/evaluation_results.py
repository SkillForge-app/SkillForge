from datetime import datetime
from typing import Annotated, Any, Literal
from typing_extensions import TypedDict

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator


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
    "hybrid_labels",
]


ComparisonStatus = Literal[
    "baseline_retained",
    "evidence_pending",
    "candidate_eligible",
]


class ResultModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvaluationUsage(ResultModel):
    calls: int = Field(ge=0)
    errors: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost_usd: float = Field(ge=0)


class EvaluationSpend(ResultModel):
    max_cost_usd: float | None = Field(gt=0)
    spent_usd: float = Field(ge=0)
    stopped_at_cap: bool
    stop_reason: str | None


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
    critical_items_by_prompt: dict[str, dict[str, dict[str, bool]]] | None = None
    rubric_items_by_prompt: dict[str, dict[str, dict[str, bool]]] | None = None


class CalibrationResult(ResultModel):
    n: int = Field(ge=0)
    matches: int = Field(ge=0)
    agreement: float | None = Field(ge=0, le=1)
    threshold: float = Field(ge=0, le=1)
    passed: bool
    reason: str | None
    cohen_kappa: float | None = Field(ge=-1, le=1)
    status: CalibrationStatus
    labels: int | None = Field(default=None, ge=0)
    minimum_labels: int | None = Field(default=None, ge=0)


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
    prompt_limit: int | None = Field(default=None, ge=0)
    prompt_ids: list[str] | None = None
    max_cost_usd: float | None = Field(default=None, gt=0)
    provenance: dict[str, Any] | None = None
    prompts: dict[str, int]
    models: dict[str, str]
    metrics: BenchmarkMetrics
    calibration: CalibrationResult
    usage: EvaluationUsage
    spend: EvaluationSpend | None = None
    models_answered: dict[
        Literal["answer", "judge"],
        dict[str, Annotated[int, Field(ge=0)]],
    ] | None = None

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


class CriticalItemComparison(ResultModel):
    rubric_id: str
    baseline_passed_prompts: int = Field(ge=0)
    candidate_passed_prompts: int = Field(ge=0)
    delta_passed_prompts: int
    non_regressed: bool
    candidate_pass_rate: float | None = Field(default=None, ge=0, le=1)
    candidate_meets_100_percent: bool | None = None


class OptimizationCriteria(ResultModel):
    minimum_skill_effect_delta: float
    skill_effect_delta: float | None
    minimum_with_skill_pass_rate: float | None = Field(default=None, ge=0, le=1)
    candidate_with_skill_pass_rate: float | None = Field(default=None, ge=0, le=1)
    minimum_skill_uplift: float | None = Field(default=None, ge=0, le=1)
    candidate_skill_uplift: float | None = Field(default=None, ge=-1, le=1)
    passed: bool
    critical_items: list[CriticalItemComparison]


class SimpleComparisonReason(ResultModel):
    code: Literal[
        "benchmark_runs_not_live",
        "skill_not_reviewed",
        "calibration_missing",
        "calibration_not_passed",
        "calibration_result_missing",
        "calibration_result_not_passed",
        "calibration_calls_failed",
        "calibration_not_live",
    ]


class SkillEffectReason(ResultModel):
    code: Literal["skill_effect_below_threshold"]
    observed: float
    required: float


class CriticalItemRegressionReason(ResultModel):
    code: Literal["critical_item_regressed"]
    rubric_id: str
    baseline_passed_prompts: int = Field(ge=0)
    candidate_passed_prompts: int = Field(ge=0)


class CalibrationLabelsReason(ResultModel):
    code: Literal["calibration_labels_insufficient"]
    labels: Any
    minimum_labels: int = Field(ge=16)


class CalibrationIdentityReason(ResultModel):
    code: Literal["calibration_identity_mismatch"]
    field: Literal[
        "dataset",
        "dataset_version",
        "dataset_sha256",
        "skill",
        "judge_model",
        "judge_prompt_version",
    ]


class OverallPassRateReason(ResultModel):
    code: Literal["overall_pass_rate_below_threshold"]
    observed: float = Field(ge=0, le=1)
    required: float = Field(ge=0, le=1)


class SkillUpliftReason(ResultModel):
    code: Literal["skill_uplift_below_threshold"]
    observed: float = Field(ge=-1, le=1)
    required: float = Field(ge=0, le=1)


class CriticalItemThresholdReason(ResultModel):
    code: Literal["critical_item_below_100_percent"]
    rubric_id: str
    candidate_passed_prompts: int = Field(ge=0)
    required_prompts: int = Field(ge=1)


class BenchmarkErrorsReason(ResultModel):
    code: Literal["benchmark_errors"]
    run: Literal["baseline", "candidate"]
    errors: Any


class LLMCallErrorsReason(ResultModel):
    code: Literal["llm_call_errors"]
    run: Literal["baseline", "candidate"]
    errors: Any


class BenchmarkIncompleteDetailPayload(TypedDict):
    code: Literal["benchmark_incomplete"]
    detail: str


class BenchmarkIncompleteRunPayload(TypedDict):
    code: Literal["benchmark_incomplete"]
    run: Literal["baseline", "candidate"]
    status: Any


class BenchmarkIncompleteReason(ResultModel):
    code: Literal["benchmark_incomplete"]
    detail: str | None = None
    run: Literal["baseline", "candidate"] | None = None
    status: Any = None

    @model_validator(mode="after")
    def validate_reason_shape(self) -> "BenchmarkIncompleteReason":
        fields = self.model_fields_set - {"code"}

        if fields == {"detail"} and self.detail is not None:
            return self

        if fields == {"run", "status"} and self.run is not None:
            return self

        raise ValueError("Invalid benchmark_incomplete reason shape")

    @model_serializer(mode="plain")
    def serialize_reason(
        self,
    ) -> BenchmarkIncompleteDetailPayload | BenchmarkIncompleteRunPayload:
        if self.detail is not None:
            return {"code": self.code, "detail": self.detail}

        assert self.run is not None

        return {
            "code": self.code,
            "run": self.run,
            "status": self.status,
        }


class EmptyComparisonRates(ResultModel):
    pass


ComparisonReason = Annotated[
    SimpleComparisonReason
    | SkillEffectReason
    | CriticalItemRegressionReason
    | CalibrationLabelsReason
    | CalibrationIdentityReason
    | OverallPassRateReason
    | SkillUpliftReason
    | CriticalItemThresholdReason
    | BenchmarkErrorsReason
    | LLMCallErrorsReason
    | BenchmarkIncompleteReason,
    Field(discriminator="code"),
]


class OptimizationComparison(ResultModel):
    report_type: Literal["optimizer_comparison"]
    status: ComparisonStatus
    reasons: list[ComparisonReason] | None = None
    evidence_ready: bool | None = None
    criteria: OptimizationCriteria | None = None
    prompt_ids: list[str] | None = None
    provenance: dict[str, Any] | None = None
    dataset: str
    dataset_version: str
    dataset_sha256: str
    skill: str
    prompt_count: int = Field(ge=0)
    prompt_versions: dict[str, int]
    models: dict[str, str]
    baseline_instructions_sha256: str
    candidate_instructions_sha256: str
    judge_calibration: Literal[
        "missing",
        "not_calibrated",
        "passed",
        "failed",
        "hybrid_labels",
    ]
    rates: ComparisonRates | EmptyComparisonRates
    interpretation: str


class CandidateSafety(ResultModel):
    verdict: Literal["allow", "block"]
    category: str | None = None
    conditions: list[str]


class OptimizationCandidate(ResultModel):
    priority_rank: int = Field(ge=1)
    area: str
    status: Literal["accepted"] = "accepted"
    spec_data: dict[str, Any]
    screening_usage: dict[str, Any] | None = None
    generation_usage: EvaluationUsage | None = None
    safety: CandidateSafety | None = None
    report: EvaluationReport
    comparison: OptimizationComparison


class RejectedOptimizationCandidate(ResultModel):
    priority_rank: int = Field(ge=1)
    area: str
    status: Literal["rejected"]
    rejection_code: str
    safety: CandidateSafety | None = None


class OptimizationResult(ResultModel):
    candidates: list[OptimizationCandidate | RejectedOptimizationCandidate]
    baseline_evaluation_id: str


class CandidateComparisonSummary(ResultModel):
    priority_rank: int = Field(ge=1)
    status: ComparisonStatus
    reasons: list[ComparisonReason]
    critical_items: list[CriticalItemComparison]


class OptimizationSummary(ResultModel):
    candidate_count: int = Field(
        ge=0,
        le=3,
        description="Number of accepted candidates successfully evaluated and compared.",
    )
    mode: Literal["fake"]
    decision: Literal["baseline_retained"]
    promotion_allowed: Literal[False]
    rejected_count: int = Field(default=0, ge=0, le=3)
    comparisons: list[CandidateComparisonSummary] = Field(default_factory=list)
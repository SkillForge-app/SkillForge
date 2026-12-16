from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from backend.app.spec.models import Target


DesignRunStatus = Literal[
    "queued",
    "running",
    "needs_input",
    "awaiting_decision",
    "completed",
    "blocked",
    "retry_later",
    "failed",
]


RequestText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=4000,
    ),
]

QuestionId = Annotated[
    str,
    StringConstraints(pattern=r"^q[1-5]$"),
]

AnswerText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=500,
    ),
]


def _unique_in_order(items: list[Target]) -> list[Target]:
    return list(dict.fromkeys(items))


def _default_targets() -> list[Target]:
    return ["claude"]


class DesignRunCreate(BaseModel):
    project_id: UUID
    request: RequestText
    gap_check_enabled: bool = False

    targets: Annotated[
        list[Target],
        AfterValidator(_unique_in_order),
    ] = Field(
        default_factory=_default_targets,
        min_length=1,
        max_length=4,
        description="Platforms the skill is for.",
    )


class AnswerIn(BaseModel):
    question_id: QuestionId

    text: AnswerText | None = Field(
        default=None,
        description="null skips the question.",
    )


class DesignRunAnswers(BaseModel):
    answers: list[AnswerIn] = Field(max_length=5)

    @field_validator("answers")
    @classmethod
    def one_answer_per_question(
        cls,
        answers: list[AnswerIn],
    ) -> list[AnswerIn]:
        ids = [item.question_id for item in answers]

        if len(ids) != len(set(ids)):
            raise ValueError(
                "send at most one answer per question"
            )

        return answers


class ClarifyingQuestion(BaseModel):
    id: QuestionId
    text: str
    about: Literal[
        "audience",
        "outputs",
        "platforms",
        "scope",
        "tone",
        "constraints",
        "domain",
    ]


class ProgressEvent(BaseModel):
    step: Literal["analyze", "clarify", "design"]
    stage: Literal[
        "started",
        "attempt",
        "repairing",
        "done",
        "failed",
    ]
    attempt: int | None = None
    message: str


class IssueRecord(BaseModel):
    path: str
    code: str
    message: str
    severity: Literal["error", "warning"] = "error"


class GapMatchResponse(BaseModel):
    skill_id: UUID
    version_id: UUID
    skill: dict[str, Any]
    score: float = Field(ge=-1, le=1)
    version_number: int | None = None
    spec: dict[str, Any] | None = None


class GapCheckResponse(BaseModel):
    verdict: Literal["exists", "similar", "new"]
    matches: list[GapMatchResponse]
    exists_threshold: float
    similar_threshold: float
    model: str
    settings_version: str


class GapDecisionRequest(BaseModel):
    action: Literal["use_existing", "customize", "generate"]
    skill_id: UUID | None = None
    version_id: UUID | None = None
    spec: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_decision(self) -> "GapDecisionRequest":
        if self.action == "generate":
            if any(
                value is not None
                for value in (self.skill_id, self.version_id, self.spec)
            ):
                raise ValueError("Generate does not require a source")
        else:
            if self.skill_id is None or self.version_id is None:
                raise ValueError("Skill and version are required")

            if self.action == "customize" and not self.spec:
                raise ValueError("Customized spec is required")

            if self.action == "use_existing" and self.spec is not None:
                raise ValueError("Use Existing cannot modify the spec")

        return self


class DesignRunResponse(BaseModel):
    gap_check_enabled: bool = False
    gap_decision: dict[str, Any] | None = None
    id: UUID
    project_id: UUID
    status: DesignRunStatus
    step: str | None
    questions: list[ClarifyingQuestion]
    progress: list[ProgressEvent]
    user_message: str | None
    error_code: str | None
    issues: list[IssueRecord]
    usage: dict[str, Any]
    spec_version_id: UUID | None
    version_number: int | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    StringConstraints,
    field_validator,
)

from backend.app.spec.models import Target


DesignRunStatus = Literal[
    "queued",
    "running",
    "needs_input",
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


class DesignRunResponse(BaseModel):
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
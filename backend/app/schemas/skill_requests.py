from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from backend.app.schemas.design_runs import (
    AnswerIn,
    ClarifyingQuestion,
    DesignRunAnswers,
    RequestText,
)
from backend.app.spec.models import Target


def _default_targets() -> list[Target]:
    return ["claude"]


class SkillRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request: RequestText
    targets: Annotated[
        list[Target],
        AfterValidator(lambda items: list(dict.fromkeys(items))),
    ] = Field(default_factory=_default_targets, min_length=1, max_length=4)


class SkillRequestAnswers(DesignRunAnswers):
    model_config = ConfigDict(extra="forbid")


class SkillRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    request_text: str
    selected_targets: list[Target]
    status: str
    questions: list[ClarifyingQuestion]
    answers: list[AnswerIn]
    created_at: datetime

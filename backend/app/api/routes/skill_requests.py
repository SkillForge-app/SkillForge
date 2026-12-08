from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.core.auth_dependencies import get_current_user
from backend.app.db.models import User
from backend.app.db.session import get_db
from backend.app.schemas.skill_requests import (
    SkillRequestAnswers,
    SkillRequestCreate,
    SkillRequestResponse,
)
from backend.app.services import skill_requests as service


router = APIRouter(
    prefix="/api/v1/skills/requests",
    tags=["Skill Requests"],
)


USAGE_LIMIT_RESPONSES: dict[int | str, dict[str, Any]] = {
    429: {
        "description": "User usage quota exceeded",
        "headers": {
            "Retry-After": {
                "schema": {"type": "integer"},
                "description": "Seconds until retry",
            },
        },
    },
    503: {
        "description": "Usage or AI service unavailable",
    },
}


@router.post(
    "",
    response_model=SkillRequestResponse,
    status_code=201,
    responses=USAGE_LIMIT_RESPONSES,
)
def create_request(
    payload: SkillRequestCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SkillRequestResponse:
    return SkillRequestResponse.model_validate(
        service.create_skill_request(db, user.id, payload)
    )


@router.get(
    "/{request_id}",
    response_model=SkillRequestResponse,
)
def read_request(
    request_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SkillRequestResponse:
    return SkillRequestResponse.model_validate(
        service.get_skill_request(db, user.id, request_id)
    )


@router.post(
    "/{request_id}/answers",
    response_model=SkillRequestResponse,
    responses=USAGE_LIMIT_RESPONSES,
)
def answer_request(
    request_id: UUID,
    payload: SkillRequestAnswers,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SkillRequestResponse:
    return SkillRequestResponse.model_validate(
        service.submit_answers(
            db, user.id, request_id, payload
        )
    )

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from backend.app.core.auth_dependencies import get_current_user
from backend.app.db.models import Rating, User
from backend.app.db.session import get_db
from backend.app.schemas.ratings import (
    RatingCreate,
    RatingResponse,
    RatingSummary,
    RatingUpdate,
)
from backend.app.services import ratings as service


router = APIRouter(
    prefix=(
        "/api/v1/registry/skills/{skill_id}"
        "/versions/{version_id}/ratings"
    ),
    tags=["Ratings"],
)


@router.post(
    "",
    status_code=201,
    response_model=RatingResponse,
    responses={
        401: {"description": "Authentication required"},
        404: {"description": "Published version not found"},
        409: {"description": "Version already rated"},
    },
)
def create_rating(
    skill_id: UUID,
    version_id: UUID,
    payload: RatingCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Rating:
    return service.create_rating(
        db, skill_id, version_id, user.id, payload
    )


@router.get(
    "",
    response_model=list[RatingResponse],
    responses={
        404: {"description": "Published version not found"},
    },
)
def list_ratings(
    skill_id: UUID,
    version_id: UUID,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> list[Rating]:
    return service.list_ratings(
        db, skill_id, version_id, limit, offset
    )


@router.get(
    "/summary",
    response_model=RatingSummary,
    responses={
        404: {"description": "Published version not found"},
    },
)
def rating_summary(
    skill_id: UUID,
    version_id: UUID,
    db: Session = Depends(get_db),
) -> RatingSummary:
    return service.rating_summary(
        db, skill_id, version_id
    )


@router.get(
    "/mine",
    response_model=RatingResponse,
    responses={
        401: {"description": "Authentication required"},
        404: {"description": "Version or rating not found"},
    },
)
def my_rating(
    skill_id: UUID,
    version_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Rating:
    service.require_public_version(
        db, skill_id, version_id
    )

    return service.get_my_rating(
        db, version_id, user.id
    )


@router.patch(
    "/mine",
    response_model=RatingResponse,
    responses={
        401: {"description": "Authentication required"},
        404: {"description": "Version or rating not found"},
    },
)
def update_rating(
    skill_id: UUID,
    version_id: UUID,
    payload: RatingUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Rating:
    return service.update_rating(
        db, skill_id, version_id, user.id, payload
    )


@router.delete(
    "/mine",
    status_code=204,
    response_class=Response,
    responses={
        401: {"description": "Authentication required"},
        404: {"description": "Version or rating not found"},
    },
)
def delete_rating(
    skill_id: UUID,
    version_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    service.delete_rating(
        db, skill_id, version_id, user.id
    )

    return Response(status_code=204)

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.db.models import Rating, Skill, SkillVersion
from backend.app.schemas.ratings import (
    RatingCreate,
    RatingSummary,
    RatingUpdate,
)


def require_public_version(
    db: Session,
    skill_id: UUID,
    version_id: UUID,
) -> SkillVersion:
    version = db.scalar(
        select(SkillVersion)
        .join(Skill, Skill.id == SkillVersion.skill_id)
        .where(
            Skill.id == skill_id,
            SkillVersion.id == version_id,
            Skill.is_public.is_(True),
        )
    )

    if version is None:
        raise HTTPException(404, "Published skill version not found")

    return version


def get_my_rating(
    db: Session,
    version_id: UUID,
    user_id: UUID,
    *,
    lock: bool = False,
) -> Rating:
    query = select(Rating).where(
        Rating.skill_version_id == version_id,
        Rating.user_id == user_id,
    )

    if lock:
        query = query.with_for_update()

    rating = db.scalar(query)

    if rating is None:
        raise HTTPException(404, "Rating not found")

    return rating


def create_rating(
    db: Session,
    skill_id: UUID,
    version_id: UUID,
    user_id: UUID,
    payload: RatingCreate,
) -> Rating:
    require_public_version(db, skill_id, version_id)

    rating = Rating(
        user_id=user_id,
        skill_version_id=version_id,
        score=payload.score,
        feedback=payload.feedback,
    )

    db.add(rating)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()

        diagnostic = getattr(exc.orig, "diag", None)

        if (
            getattr(diagnostic, "constraint_name", None)
            == "uq_rating_user_version"
        ):
            raise HTTPException(
                409,
                "User already rated this skill version",
            ) from exc

        raise

    db.refresh(rating)
    return rating


def update_rating(
    db: Session,
    skill_id: UUID,
    version_id: UUID,
    user_id: UUID,
    payload: RatingUpdate,
) -> Rating:
    require_public_version(db, skill_id, version_id)

    rating = get_my_rating(
        db, version_id, user_id, lock=True
    )

    if payload.score is not None:
        rating.score = payload.score

    if "feedback" in payload.model_fields_set:
        rating.feedback = payload.feedback

    db.commit()
    db.refresh(rating)

    return rating


def delete_rating(
    db: Session,
    skill_id: UUID,
    version_id: UUID,
    user_id: UUID,
) -> None:
    require_public_version(db, skill_id, version_id)

    rating = get_my_rating(
        db, version_id, user_id, lock=True
    )

    db.delete(rating)
    db.commit()


def list_ratings(
    db: Session,
    skill_id: UUID,
    version_id: UUID,
    limit: int,
    offset: int,
) -> list[Rating]:
    require_public_version(db, skill_id, version_id)

    return list(
        db.scalars(
            select(Rating)
            .where(Rating.skill_version_id == version_id)
            .order_by(Rating.created_at.desc(), Rating.id)
            .limit(limit)
            .offset(offset)
        ).all()
    )


def rating_summary(
    db: Session,
    skill_id: UUID,
    version_id: UUID,
) -> RatingSummary:
    require_public_version(db, skill_id, version_id)

    count, average = db.execute(
        select(
            func.count(Rating.id),
            func.avg(Rating.score),
        ).where(
            Rating.skill_version_id == version_id
        )
    ).one()

    return RatingSummary(
        skill_version_id=version_id,
        rating_count=int(count),
        average_score=(
            float(average) if average is not None else None
        ),
    )

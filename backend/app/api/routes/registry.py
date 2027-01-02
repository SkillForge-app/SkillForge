from backend.app.services.registry_embeddings import embed_text, semantic_search
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.auth_dependencies import get_current_user, require_admin
from backend.app.services.moderation import takedown_skill

from backend.app.schemas.retention_hold import (
    RetentionHoldRequest,
    RetentionHoldResponse,
)
from backend.app.services.retention_hold import set_retention_hold

from backend.app.db.models import Skill, SkillVersion, User
from backend.app.db.session import get_db
from backend.app.schemas.common import ErrorResponse, ValidationErrorResponse
from backend.app.schemas.registry import (
    SkillCreate,
    SkillTakedownRequest,
    SkillModerationResponse,
    SkillResponse,
    SkillVersionCreate,
    SkillVersionResponse,
)
from backend.app.services.registry_package import (
    RegistryPlatform,
    build_registry_package,
    package_filename,
)
from backend.app.services.registry import (
    create_skill,
    create_version,
    publish_skill,
    search_public_skills,
)

router = APIRouter(
    prefix="/api/v1/registry",
    tags=["Skill Registry"],
)


@router.post(
    "/skills",
    response_model=SkillResponse,
    status_code=201,
)
def create(
    payload: SkillCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Skill:
    return create_skill(db, user, payload.spec)


@router.get(
    "/skills",
    response_model=list[SkillResponse],
)
def list_public_skills(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> list[Skill]:
    return list(
        db.scalars(
            select(Skill)
            .where(Skill.is_public.is_(True))
            .order_by(Skill.created_at.desc(), Skill.id)
            .limit(limit)
            .offset(offset)
        ).all()
    )


@router.get(
    "/skills/mine",
    response_model=list[SkillResponse],
)
def list_my_skills(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[Skill]:
    return list(
        db.scalars(
            select(Skill)
            .where(Skill.user_id == user.id)
            .order_by(Skill.created_at.desc(), Skill.id)
            .limit(limit)
            .offset(offset)
        ).all()
    )


@router.get(
    "/skills/search",
    response_model=list[SkillResponse],
)
def search_skills(
    q: str = Query(..., min_length=1, max_length=300),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> list[Skill]:
    if not q.strip():
        raise HTTPException(422, "Search query cannot be empty")

    return search_public_skills(
        db, q.strip(), limit, offset
    )


@router.get(
    "/skills/semantic-search",
    response_model=list[SkillResponse],
    responses={
        503: {"description": "Embedding service unavailable"},
    },
)
def semantic_search_skills(
    q: str = Query(..., min_length=1, max_length=300),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> list[Skill]:
    if not q.strip():
        raise HTTPException(422, "Search query cannot be empty")

    vector = embed_text(q.strip(), query=True)
    return semantic_search(db, vector, limit, offset)


@router.get(
    "/skills/{skill_id}",
    response_model=SkillResponse,
)
def read_skill(
    skill_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Skill:
    skill = db.get(Skill, skill_id)

    if skill is None or (
        not skill.is_public
        and skill.user_id != user.id
        and user.role != "admin"
    ):
        raise HTTPException(404, "Skill not found")

    return skill


@router.post(
    "/skills/{skill_id}/versions",
    response_model=SkillVersionResponse,
    status_code=201,
)
def add_version(
    skill_id: UUID,
    payload: SkillVersionCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SkillVersion:
    return create_version(
        db, skill_id, user, payload.spec
    )


@router.post(
    "/skills/{skill_id}/publish",
    response_model=SkillResponse,
    responses={
        401: {"description": "Authentication required"},
        404: {"description": "Skill not found"},
        409: {"description": "Publication conflict"},
        422: {"description": "Invalid SkillSpec"},
    },
)
def publish(
    skill_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Skill:
    return publish_skill(db, skill_id, user)


@router.get(
    "/skills/{skill_id}/versions",
    response_model=list[SkillVersionResponse],
)
def list_skill_versions(
    skill_id: UUID,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[SkillVersion]:
    read_skill(skill_id, db, user)

    return list(
        db.scalars(
            select(SkillVersion)
            .where(SkillVersion.skill_id == skill_id)
            .order_by(SkillVersion.version_number.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )


@router.get(
    "/skills/{skill_id}/versions/{version_id}",
    response_model=SkillVersionResponse,
)
def read_skill_version(
    skill_id: UUID,
    version_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SkillVersion:
    read_skill(skill_id, db, user)

    version = db.scalar(
        select(SkillVersion).where(
            SkillVersion.id == version_id,
            SkillVersion.skill_id == skill_id,
        )
    )

    if version is None:
        raise HTTPException(404, "Skill version not found")

    return version


@router.get(
    "/skills/{skill_id}/versions/{version_number}/package",
    response_class=Response,
    responses={
        200: {
            "description": "Skill package ZIP archive for the platform",
            "content": {
                "application/zip": {
                    "schema": {"type": "string", "format": "binary"},
                },
            },
            "headers": {
                "Content-Disposition": {
                    "description": "Attachment filename",
                    "schema": {"type": "string"},
                },
            },
        },
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {
            "model": ErrorResponse,
            "description": "Skill, version or platform package not found",
        },
        409: {
            "model": ErrorResponse,
            "description": "Skill taken down, under moderation, or package unavailable",
        },
        410: {
            "model": ErrorResponse,
            "description": "Package removed by the retention policy",
        },
        422: {
            "model": ValidationErrorResponse,
            "description": "Invalid version number or platform",
        },
    },
)
def download_skill_package(
    skill_id: UUID,
    version_number: int = Path(..., ge=1, le=2147483647),
    platform: RegistryPlatform = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    skill, version, package = build_registry_package(
        db, skill_id, version_number, platform, user
    )

    filename = package_filename(skill, version, platform)

    return Response(
        content=package.data,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )



@router.post(
    "/skills/{skill_id}/takedown",
    response_model=SkillModerationResponse,
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Admin access required"},
        404: {"model": ErrorResponse, "description": "Skill not found"},
        422: {"model": ErrorResponse | ValidationErrorResponse, "description": "Invalid takedown reason"},
    },
)
def takedown(
    skill_id: UUID,
    payload: SkillTakedownRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> Skill:
    return takedown_skill(
        db, skill_id, admin, payload.reason
    )


@router.patch(
    "/skills/{skill_id}/retention-hold",
    response_model=RetentionHoldResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse | ValidationErrorResponse},
    },
)
def update_retention_hold(
    skill_id: UUID,
    payload: RetentionHoldRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> Skill:
    skill = set_retention_hold(
        db,
        skill_id,
        admin,
        retention_hold=payload.retention_hold,
        reason=payload.retention_hold_reason,
    )

    db.commit()
    db.refresh(skill)

    return skill

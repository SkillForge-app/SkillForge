from backend.app.services.registry_embeddings import (
    embed_text,
    save_embedding,
    skill_embedding_text,
)

from dataclasses import asdict
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, literal_column, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnClause

from backend.app.db.models import Skill, SkillVersion, User
from backend.app.spec.models import SkillSpec
from backend.app.spec.validator import validate_spec
from backend.app.services.moderation_blocklist import (
    ensure_spec_not_blocked,
    lock_moderation_transaction,
)


def get_owned_skill(
    db: Session,
    skill_id: UUID,
    user: User,
) -> Skill:
    skill = db.scalar(
        select(Skill)
        .where(Skill.id == skill_id)
        .with_for_update()
    )

    if skill is None or (
        skill.user_id != user.id and user.role != "admin"
    ):
        raise HTTPException(
            status_code=404,
            detail="Skill not found",
        )

    return skill


def create_skill(
    db: Session,
    user: User,
    spec: SkillSpec,
) -> Skill:
    validate_registry_spec(spec)

    skill = Skill(
        user_id=user.id,
        name=spec.skill.name,
        description=spec.skill.summary,
        is_public=False,
    )

    db.add(skill)
    db.flush()

    version = SkillVersion(
        skill_id=skill.id,
        version_number=1,
        spec_data=spec.model_dump(mode="json"),
    )

    db.add(version)
    db.commit()
    db.refresh(skill)

    return skill


def create_version(
    db: Session,
    skill_id: UUID,
    user: User,
    spec: SkillSpec,
) -> SkillVersion:
    lock_moderation_transaction(db)

    skill = get_owned_skill(db, skill_id, user)

    if skill.taken_down_at is not None:
        raise HTTPException(
            status_code=409,
            detail="Skill is under administrative moderation",
        )


    if spec.skill.name != skill.name:
        raise HTTPException(
            status_code=422,
            detail="Skill name cannot change between versions",
        )

    validate_registry_spec(spec)

    latest = db.scalar(
        select(func.max(SkillVersion.version_number))
        .where(SkillVersion.skill_id == skill.id)
    )

    version = SkillVersion(
        skill_id=skill.id,
        version_number=(latest or 0) + 1,
        spec_data=spec.model_dump(mode="json"),
    )

    existing_versions = db.scalars(
        select(SkillVersion)
        .where(SkillVersion.skill_id == skill.id)
    ).all()

    for existing_version in existing_versions:
        existing_spec = validate_spec(
            existing_version.spec_data
        )

        if (
            existing_spec.spec is not None
            and existing_spec.spec.skill.version
            == spec.skill.version
        ):
            raise HTTPException(
                409, "Skill version already exists"
            )

    if skill.is_public:
        ensure_spec_not_blocked(
            db, spec.model_dump(mode="json")
        )

    vector = (
        embed_text(skill_embedding_text(spec))
        if skill.is_public
        else None
    )

    try:
        db.add(version)
        db.flush()

        if vector is not None:
            save_embedding(
                db,
                skill.id,
                version.id,
                vector,
            )

        skill.description = spec.skill.summary
        db.commit()

    except Exception:
        db.rollback()
        raise

    db.refresh(version)

    return version


def search_public_skills(
    db: Session,
    query: str,
    limit: int = 20,
    offset: int = 0,
) -> list[Skill]:
    language: ColumnClause[str] = literal_column("'english'")
    document = func.to_tsvector(
        language,
        Skill.name + " " + func.coalesce(Skill.description, ""),
    )

    search_query = func.websearch_to_tsquery(language, query)
    rank = func.ts_rank(document, search_query)

    statement = (
        select(Skill)
        .where(
            Skill.is_public.is_(True),
            document.op("@@")(search_query),
        )
        .order_by(rank.desc(), Skill.id)
        .limit(limit)
        .offset(offset)
    )

    return list(db.scalars(statement).all())


def validate_registry_spec(spec: SkillSpec) -> None:
    result = validate_spec(spec.model_dump(mode="json"))

    if not result.ok:
        raise HTTPException(
            status_code=422,
            detail=[asdict(issue) for issue in result.errors],
        )


def publish_skill(
    db: Session,
    skill_id: UUID,
    user: User,
) -> Skill:
    lock_moderation_transaction(db)

    skill = get_owned_skill(db, skill_id, user)

    if skill.taken_down_at is not None:
        raise HTTPException(
            status_code=409,
            detail="Skill is under administrative moderation",
        )


    versions = db.scalars(
        select(SkillVersion)
        .where(SkillVersion.skill_id == skill.id)
    ).all()

    for version in versions:
        ensure_spec_not_blocked(db, version.spec_data)

    if skill.is_public:
        return skill

    latest = db.scalar(
        select(SkillVersion)
        .where(SkillVersion.skill_id == skill.id)
        .order_by(SkillVersion.version_number.desc())
        .limit(1)
    )

    if latest is None:
        raise HTTPException(409, "Skill has no versions")

    result = validate_spec(latest.spec_data)

    if not result.ok or result.spec is None:
        raise HTTPException(
            status_code=422,
            detail=[asdict(issue) for issue in result.errors],
        )

    if result.spec.skill.name != skill.name:
        raise HTTPException(422, "Skill name mismatch")

    existing = db.scalar(
        select(Skill.id)
        .where(
            Skill.name == skill.name,
            Skill.is_public.is_(True),
            Skill.id != skill.id,
        )
    )

    if existing is not None:
        raise HTTPException(
            409, "A published skill with this name already exists"
        )

    ensure_spec_not_blocked(
        db, result.spec.model_dump(mode="json")
    )

    vector = embed_text(
        skill_embedding_text(result.spec)
    )

    try:
        save_embedding(
            db,
            skill.id,
            latest.id,
            vector,
        )

        skill.description = result.spec.skill.summary
        skill.is_public = True

        db.commit()
    except IntegrityError as exc:
        db.rollback()

        if getattr(exc.orig, "sqlstate", None) != "23505":
            raise

        raise HTTPException(
            409, "A published skill with this name already exists"
        ) from exc

    db.refresh(skill)
    return skill

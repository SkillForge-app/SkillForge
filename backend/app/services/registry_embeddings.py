import asyncio
import json
import math
from importlib import import_module
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from backend.app.db.models import Skill
from backend.app.spec.models import SkillSpec

EMBEDDING_MODEL = "local/BAAI/bge-small-en-v1.5"
EMBEDDING_DIMENSIONS = 384


def skill_embedding_text(spec: SkillSpec) -> str:
    skill = spec.skill
    domain = skill.domain.replace("/", " ").replace("-", " ")

    result = (
        f"{skill.title}. A {skill.kind} skill "
        f"for {domain}. {skill.summary}"
    )

    if spec.triggers.use_when:
        result += (
            " Use when: "
            + "; ".join(spec.triggers.use_when)
            + "."
        )

    return result


def normalize_vector(vector: list[float]) -> list[float]:
    if len(vector) != EMBEDDING_DIMENSIONS:
        raise ValueError("Invalid embedding dimensions")

    if not all(math.isfinite(value) for value in vector):
        raise ValueError("Invalid embedding values")

    norm = math.sqrt(sum(value * value for value in vector))

    if norm == 0:
        raise ValueError("Empty embedding vector")

    return [value / norm for value in vector]


def embed_text(value: str) -> list[float]:
    try:
        llm = import_module("core.llm")

        role = llm.load_config().role("embedding")

        if (
            role.model != EMBEDDING_MODEL
            or role.dimensions != EMBEDDING_DIMENSIONS
        ):
            raise ValueError("Incompatible embedding model")

        vectors = asyncio.run(
            llm.embed([value], model_role="embedding")
        )

        return normalize_vector(vectors[0])

    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Registry embedding service unavailable",
        ) from exc


def save_embedding(
    db: Session,
    skill_id: UUID,
    version_id: UUID,
    vector: list[float],
) -> None:
    db.execute(
        text("""
            INSERT INTO skill_registry_embeddings (
                skill_id,
                skill_version_id,
                embedding,
                embedding_model
            )
            VALUES (
                :skill_id,
                :version_id,
                CAST(:embedding AS vector),
                :model
            )
            ON CONFLICT (skill_id) DO UPDATE SET
                skill_version_id = EXCLUDED.skill_version_id,
                embedding = EXCLUDED.embedding,
                embedding_model = EXCLUDED.embedding_model,
                updated_at = now()
        """),
        {
            "skill_id": skill_id,
            "version_id": version_id,
            "embedding": json.dumps(normalize_vector(vector)),
            "model": EMBEDDING_MODEL,
        },
    )


def semantic_search(
    db: Session,
    vector: list[float],
    limit: int = 20,
    offset: int = 0,
) -> list[Skill]:
    ranked = db.execute(
        text("""
            SELECT s.id
            FROM skill_registry_embeddings e
            JOIN skills s ON s.id = e.skill_id
            JOIN skill_versions v
                ON v.id = e.skill_version_id
                AND v.skill_id = s.id
            WHERE s.is_public IS TRUE
                AND e.embedding_model = :model
            ORDER BY
                e.embedding <=> CAST(:embedding AS vector),
                s.id
            LIMIT :limit OFFSET :offset
        """),
        {
            "embedding": json.dumps(normalize_vector(vector)),
            "model": EMBEDDING_MODEL,
            "limit": limit,
            "offset": offset,
        },
    ).scalars().all()

    if not ranked:
        return []

    skills = db.scalars(
        select(Skill).where(
            Skill.id.in_(ranked),
            Skill.is_public.is_(True),
        )
    ).all()

    by_id = {skill.id: skill for skill in skills}

    return [
        by_id[skill_id]
        for skill_id in ranked
        if skill_id in by_id
    ]

"""BE-11: Rebuild registry embeddings after model changes."""

from sqlalchemy import select, text

from backend.app.db.models import Skill, SkillVersion
from backend.app.db.session import SessionLocal
from backend.app.services.registry_embeddings import (
    EMBEDDING_MODEL,
    EMBEDDING_VERSION,
    embed_text,
    save_embedding,
    skill_embedding_text,
)
from backend.app.spec.validator import validate_spec


def main() -> None:
    rebuilt = 0

    with SessionLocal() as db:
        try:
            skills = db.scalars(
                select(Skill)
                .where(Skill.is_public.is_(True))
                .order_by(Skill.id)
                .with_for_update()
            ).all()

            for skill in skills:
                version = db.scalar(
                    select(SkillVersion)
                    .where(SkillVersion.skill_id == skill.id)
                    .order_by(SkillVersion.version_number.desc())
                    .limit(1)
                )

                if version is None:
                    raise RuntimeError(
                        f"Missing version for skill {skill.id}"
                    )

                result = validate_spec(version.spec_data)

                if not result.ok or result.spec is None:
                    raise RuntimeError(
                        f"Invalid SkillSpec: {skill.id}"
                    )

                vector = embed_text(
                    skill_embedding_text(result.spec)
                )

                save_embedding(
                    db,
                    skill.id,
                    version.id,
                    vector,
                )

                rebuilt += 1

            db.commit()

        except Exception:
            db.rollback()
            raise

        stale = db.execute(
            text("""
                SELECT count(*)
                FROM skill_registry_embeddings e
                JOIN skills s ON s.id = e.skill_id
                WHERE s.is_public IS TRUE
                AND (
                    e.embedding_model <> :model
                    OR e.embedding_version <> :version
                )
            """),
            {
                "model": EMBEDDING_MODEL,
                "version": EMBEDDING_VERSION,
            },
        ).scalar_one()

        print("Rebuilt embeddings:", rebuilt)
        print("Stale public embeddings:", stale)

        if stale != 0:
            raise RuntimeError("Stale embeddings remain")

        print("REGISTRY EMBEDDING REBUILD PASSED")


if __name__ == "__main__":
    main()

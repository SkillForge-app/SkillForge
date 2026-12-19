import asyncio
import json
from collections.abc import Callable, Sequence
from importlib import import_module
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.services.registry_embeddings import (
    EMBEDDING_DIMENSIONS,
    EMBEDDING_MODEL,
    EMBEDDING_VERSION,
    normalize_vector,
)


class RegistrySkillIndex:
    """PostgreSQL implementation of the AI-08 SkillIndex contract."""

    def __init__(
        self,
        session_factory: Callable[[], Session],
        *,
        pin_versions: bool = False,
    ) -> None:
        self.session_factory = session_factory
        self.pin_versions = pin_versions

    def info(self) -> Any:
        gap = import_module("core.analysis.gap_checker")

        with self.session_factory() as db:
            db.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
            rows = db.execute(
                text("""
                    SELECT
                        e.embedding_model,
                        e.embedding_version,
                        vector_dims(e.embedding) AS dimensions,
                        count(*) AS total
                    FROM skill_registry_embeddings e
                    JOIN skills s ON s.id = e.skill_id
                    JOIN skill_versions v
                        ON v.id = e.skill_version_id
                        AND v.skill_id = s.id
                    WHERE s.is_public IS TRUE
                    GROUP BY
                        e.embedding_model,
                        e.embedding_version,
                        vector_dims(e.embedding)
                """)
            ).mappings().all()

        if not rows:
            return gap.IndexInfo(0, None, None)

        if len(rows) != 1:
            raise ValueError("Registry contains incompatible embeddings")

        row = rows[0]

        if row["embedding_version"] != EMBEDDING_VERSION:
            raise ValueError("Registry embedding rebuild required")

        return gap.IndexInfo(
            int(row["total"]),
            row["embedding_model"],
            int(row["dimensions"]),
        )

    async def search(
        self,
        vector: Sequence[float],
        k: int,
    ) -> list[tuple[Any, float]]:
        if not 1 <= k <= 20:
            raise ValueError("k must be between 1 and 20")

        normalized = normalize_vector(list(vector))

        return await asyncio.to_thread(
            self._search,
            normalized,
            k,
        )

    def _search(
        self,
        vector: list[float],
        k: int,
    ) -> list[tuple[Any, float]]:
        gap = import_module("core.analysis.gap_checker")
        models = import_module("core.spec.models")

        with self.session_factory() as db:
            db.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
            rows = db.execute(
                text("""
                    SELECT
                        s.id AS skill_id,
                        v.id AS version_id,
                        v.spec_data,
                        1 - (
                            e.embedding <=>
                            CAST(:embedding AS vector)
                        ) AS score
                    FROM skill_registry_embeddings e
                    JOIN skills s ON s.id = e.skill_id
                    JOIN skill_versions v
                        ON v.id = e.skill_version_id
                        AND v.skill_id = s.id
                    WHERE s.is_public IS TRUE
                        AND e.embedding_model = :model
                        AND e.embedding_version = :version
                        AND vector_dims(e.embedding) = :dimensions
                    ORDER BY
                        round(
                            (1 - (
                                e.embedding <=>
                                CAST(:embedding AS vector)
                            ))::numeric,
                            6
                        ) DESC,
                        s.name COLLATE "C"
                    LIMIT :limit
                """),
                {
                    "embedding": json.dumps(vector),
                    "model": EMBEDDING_MODEL,
                    "version": EMBEDDING_VERSION,
                    "dimensions": EMBEDDING_DIMENSIONS,
                    "limit": k,
                },
            ).mappings().all()

        results: list[tuple[Any, float]] = []

        for row in rows:
            spec = models.SkillSpec.model_validate_json(
                json.dumps(row["spec_data"])
            )
            card = gap.SkillCard.from_spec(spec)

            if self.pin_versions:
                card = card.model_copy(
                    update={
                        "id": f"registry:{row['skill_id']}/{row['version_id']}"
                    }
                )

            score = max(
                -1.0,
                min(1.0, float(row["score"])),
            )

            results.append((card, score))

        return results

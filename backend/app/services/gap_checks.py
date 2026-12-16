"""Run and persist AI registry gap checks."""

import asyncio
import logging
import os
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from backend.app.db.models import DesignRun
from backend.app.pipeline.core_adapter import import_ai_module
from backend.app.schemas.design_runs import GapCheckResponse
from backend.app.services.registry_index import RegistrySkillIndex

logger = logging.getLogger(__name__)


def serialize_result(result: Any) -> GapCheckResponse:
    data = result.model_dump(mode="json")
    matches = []

    for match in data["matches"]:
        card = match["skill"]
        prefix, identifier = card["id"].split(":", 1)
        if prefix != "registry":
            raise ValueError("Unexpected gap source")

        skill_id, version_id = identifier.split("/", 1)

        matches.append({
            "skill_id": UUID(skill_id),
            "version_id": UUID(version_id),
            "skill": card,
            "score": match["score"],
        })

    data["matches"] = matches
    return GapCheckResponse.model_validate(data)


async def check_registry_gap(
    analyzed: dict[str, Any],
) -> GapCheckResponse:
    from backend.app.db.session import SessionLocal

    analysis = import_ai_module("core.analysis")
    gap = import_ai_module("core.analysis.gap_checker")

    request = analysis.AnalyzedRequest.model_validate(analyzed)

    result = await gap.check_gap(
        request,
        indexes=[
            RegistrySkillIndex(
                SessionLocal,
                pin_versions=True,
            )
        ],
        k=5,
    )

    return serialize_result(result)


def prepare_gap_check(
    db: Session,
    run: DesignRun,
    pipeline: Any,
) -> None:
    db.refresh(run, with_for_update=True)

    if run.status != "awaiting_decision":
        return

    usage = dict(run.usage or {})

    try:
        if run.analyzed is None:
            raise ValueError("Missing analyzed request")

        if os.getenv(
            "SKILLFORGE_PIPELINE", "real"
        ).strip().lower() != "real":
            raise RuntimeError("Live gap check disabled in fake mode")

        llm = import_ai_module("core.llm")

        with llm.track_usage() as tracked:
            try:
                with pipeline.budget_context(
                    str(run.id),
                    float(usage.get("cost_usd", 0)),
                ):
                    result = asyncio.run(
                        check_registry_gap(run.analyzed)
                    )
            finally:
                for key, value in asdict(tracked).items():
                    if isinstance(value, (int, float)):
                        usage[key] = usage.get(key, 0) + value

        run.gap_result = result.model_dump(mode="json")
        run.error_code = None
        run.user_message = None

    except Exception as exc:
        logger.warning(
            "Gap check unavailable for run %s: %s",
            run.id,
            type(exc).__name__,
        )
        run.gap_result = None
        run.error_code = "gap_check_unavailable"
        run.user_message = "Gap check temporarily unavailable."

    run.usage = usage
    run.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(run)

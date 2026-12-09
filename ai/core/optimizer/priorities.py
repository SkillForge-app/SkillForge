"""Validate AI-24 priority files and create deterministic AI-23 work plans."""

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from core.feedback.priorities import spec_field_exists
from core.feedback.types import PrioritiesFile, Priority


class OptimizerInputError(ValueError):
    """The priorities input cannot safely drive an optimizer run."""


@dataclass(frozen=True)
class OptimizationWorkItem:
    """One eligible AI-24 row, in the contract's global rank order."""

    priority: Priority
    needs_benchmark_analysis: bool


@dataclass(frozen=True)
class OptimizationPlan:
    """Reproducible inputs and the ordered rows for one skill version."""

    skill: str
    version: str
    format_version: str
    as_of: str
    settings_version: str
    ratings_sha256: str
    requests_sha256: str
    work_items: tuple[OptimizationWorkItem, ...]


def load_priorities(path: Path) -> PrioritiesFile:
    """Load a JSON priorities file under the AI-24 schema.

    Error messages identify the input path and validation location, but never include the
    input contents.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise OptimizerInputError(f"cannot read priorities file: {path}") from exc

    try:
        return PrioritiesFile.model_validate_json(raw)
    except (ValidationError, ValueError, json.JSONDecodeError) as exc:
        if isinstance(exc, ValidationError):
            locations = sorted(
                "/" + "/".join(str(part) for part in error["loc"])
                for error in exc.errors(include_input=False)
            )
            detail = ", ".join(locations[:8]) or "/"
        else:
            detail = "invalid JSON"
        raise OptimizerInputError(f"invalid priorities file {path}: {detail}") from exc


def plan_optimization(
    priorities: PrioritiesFile, *, skill: str, version: str
) -> OptimizationPlan:
    """Select eligible rows for one skill version without changing contract order.

    Rows with insufficient evidence are skipped. Field paths are checked against SkillSpec
    before they can be passed to a model. Areas without fields in the contract require AI-16
    benchmark failure analysis as their source of direction.
    """
    matching_skills = [
        item
        for item in priorities.skills
        if item.skill == skill and item.version == version
    ]
    if len(matching_skills) != 1:
        raise OptimizerInputError(f"expected one skill summary for {skill}@{version}")

    rows = [row for row in priorities.priorities if row.skill == skill and row.version == version]
    eligible: list[OptimizationWorkItem] = []
    seen_areas: set[str] = set()
    for row in rows:
        if row.area in seen_areas:
            raise OptimizerInputError(f"duplicate priority area for {skill}@{version}: {row.area}")
        seen_areas.add(row.area)
        if row.insufficient_evidence != matching_skills[0].insufficient_evidence:
            raise OptimizerInputError(
                f"inconsistent evidence status for {skill}@{version} priority rank {row.rank}"
            )
        if row.insufficient_evidence:
            continue
        invalid_fields = [field for field in row.fields if not spec_field_exists(field)]
        if invalid_fields:
            raise OptimizerInputError(
                f"unknown SkillSpec field path in {skill}@{version} priority rank {row.rank}"
            )
        needs_analysis = not row.fields or row.area in {"examples", "granularity", "unspecified"}
        eligible.append(
            OptimizationWorkItem(priority=row, needs_benchmark_analysis=needs_analysis)
        )

    return OptimizationPlan(
        skill=skill,
        version=version,
        format_version=priorities.format_version,
        as_of=priorities.as_of.isoformat(),
        settings_version=priorities.settings_version,
        ratings_sha256=priorities.inputs.ratings_sha256,
        requests_sha256=priorities.inputs.requests_sha256,
        work_items=tuple(eligible),
    )

"""Load a verified seed release and target-specific descriptions for AI-17."""

import hashlib
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from core.spec import PLATFORM_LIMITS, Target
from evaluation.benchmarks.dataset import PromptRecord, SkillRecord, verify_release


class TriggerProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    skill: str = Field(min_length=1)
    target: Target
    description: str = Field(min_length=1)

    @field_validator("description")
    @classmethod
    def description_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("trigger description must not be blank")
        return value


class TriggerProfiles(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset: str = Field(min_length=1)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    dataset_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    profiles: list[TriggerProfile] = Field(min_length=1)


class TriggerRelease(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset: str
    version: str
    dataset_sha256: str
    skills: tuple[SkillRecord, ...]
    prompts: tuple[PromptRecord, ...]


def _read_jsonl(path: Path, model: type[BaseModel]) -> tuple[Any, ...]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValueError(f"cannot read {path.name}: {type(exc).__name__}") from None
    records = []
    for line_number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            records.append(model.model_validate_json(line))
        except ValidationError as exc:
            raise ValueError(
                f"invalid record in {path.name}:{line_number} ({type(exc).__name__})"
            ) from None
    return tuple(records)


def load_release(release_dir: Path) -> TriggerRelease:
    """Load every seed skill and prompt, refusing an invalid or modified release."""
    manifest_path = release_dir / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read release manifest ({type(exc).__name__})") from None
    issues = verify_release(release_dir)
    if issues:
        raise ValueError(
            f"benchmark release failed integrity verification ({len(issues)} issue(s))"
        )

    skills = _read_jsonl(release_dir / "skills.jsonl", SkillRecord)
    prompts = _read_jsonl(release_dir / "prompts.jsonl", PromptRecord)
    if not skills or not prompts:
        raise ValueError("benchmark release has no skills or prompts")
    return TriggerRelease(
        dataset=manifest["dataset"],
        version=manifest["version"],
        dataset_sha256=manifest["dataset_sha256"],
        skills=skills,
        prompts=prompts,
    )


def load_profiles(path: Path, release: TriggerRelease) -> tuple[TriggerProfile, ...]:
    """Require one exact AI-14 description for every skill and supported target."""
    try:
        raw = path.read_bytes()
        data = TriggerProfiles.model_validate_json(raw)
    except (OSError, ValidationError, ValueError) as exc:
        raise ValueError(f"invalid trigger profile file ({type(exc).__name__})") from None
    if (
        data.dataset != release.dataset
        or data.version != release.version
        or data.dataset_sha256 != release.dataset_sha256
    ):
        raise ValueError("trigger profiles do not match the verified benchmark release")

    skills = {skill.name: skill for skill in release.skills}
    expected = {(skill.name, target) for skill in release.skills for target in skill.targets}
    actual = [(profile.skill, profile.target) for profile in data.profiles]
    if len(actual) != len(set(actual)):
        raise ValueError("trigger profiles contain duplicate skill/target pairs")
    if set(actual) != expected:
        raise ValueError(
            f"trigger profiles must cover every seed skill/target pair "
            f"({len(expected)} expected, {len(actual)} supplied)"
        )
    for profile in data.profiles:
        limit = PLATFORM_LIMITS[profile.target].description
        if len(profile.description) > limit:
            raise ValueError(
                f"trigger description exceeds the {profile.target} limit ({limit} characters)"
            )
        if profile.skill not in skills:
            raise ValueError("trigger profile refers to a skill outside the verified release")
    return tuple(sorted(data.profiles, key=lambda p: (p.skill, p.target)))


def profiles_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

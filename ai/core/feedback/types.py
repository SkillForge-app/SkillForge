"""Contract A5 (AI-24, for AI-23): user ratings in, optimizer priorities out.

Input: DE-12 `skill_rated` events (proposal v4, plus the proposed `feedback_categories`
property) and request links (request_id -> SkillSpec skill.name and skill.version).
Output: a priorities file the optimizer (AI-23) reads, one row per skill version and area of
the SkillSpec to improve. The models below are the contract; `priorities.schema.json` is
exported from them. Changing either side is a contract change: a pull request that both the
Track A and Track B leads approve (A5 = B4). See docs/ai/ratings-priorities.md.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal, get_args
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from core.spec.models import SkillName, Version

FORMAT_VERSION = "0.1"
SCHEMA_ID = f"urn:skillforge:optimizer-priorities:{FORMAT_VERSION}"
SCHEMA_PATH = Path(__file__).with_name("priorities.schema.json")

# ------------------------------------------------------------------ closed vocabularies

# Proposed for DE-12 (an optional, additive property of `skill_rated`), FE-16 and BE-12. A
# closed list, so it fits DE-12's rule that no payload carries the user's own text.
FeedbackCategory = Literal[
    "did_not_trigger",
    "triggered_when_not_needed",
    "steps_unclear",
    "steps_missing",
    "facts_wrong_or_outdated",
    "knowledge_missing",
    "unsafe_or_overreaching",
    "too_restrictive",
    "output_format_wrong",
    "needs_examples",
    "too_broad",
    "too_narrow",
]
# The optimizer's variables (spec section 9), plus `unspecified`: low ratings that named no
# category, which only a benchmark failure analysis can place.
Area = Literal[
    "trigger_wording",
    "procedure_detail",
    "knowledge_depth",
    "guardrail_strength",
    "output_structure",
    "examples",
    "granularity",
    "unspecified",
]
Platform = Literal["claude_code", "codex"]  # DE-12's envelope column
RatingValue = Literal["1", "2", "3", "4", "5"]  # JSON object keys of `rating_counts`

FEEDBACK_CATEGORIES: tuple[FeedbackCategory, ...] = get_args(FeedbackCategory)
AREAS: tuple[Area, ...] = get_args(Area)
PLATFORMS: tuple[Platform, ...] = get_args(Platform)
RATING_VALUES: tuple[RatingValue, ...] = get_args(RatingValue)

# DE-12's safety net: property names that usually carry personal data or free text.
FORBIDDEN_PROPERTY_NAMES = frozenset(
    {
        "email",
        "name",
        "user_name",
        "password",
        "token",
        "prompt",
        "request_text",
        "comment",
        "text",
        "url",
        "ip",
        "ip_address",
        "user_agent",
    }
)


class FeedbackInputError(ValueError):
    """A ratings or request-links file is invalid. Messages never include input values."""


def _unique(items: list[FeedbackCategory]) -> list[FeedbackCategory]:
    if len(set(items)) != len(items):
        raise ValueError("a feedback category is listed twice")
    return items


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


UtcDatetime = Annotated[AwareDatetime, AfterValidator(_utc)]
Score = Annotated[float, Field(ge=0, le=1)]
Count = Annotated[int, Field(ge=0)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ------------------------------------------------------------------ input


class RatingProperties(_Model):
    """`properties` of a DE-12 `skill_rated` event, version 1."""

    request_id: UUID
    rating: Annotated[int, Field(strict=True, ge=1, le=5)] = Field(
        description="A whole number from 1 to 5 (DE-12)."
    )
    feedback_categories: Annotated[
        list[FeedbackCategory],
        Field(max_length=len(FEEDBACK_CATEGORIES), json_schema_extra={"uniqueItems": True}),
        AfterValidator(_unique),
    ] = Field(
        default_factory=list,
        description="PROPOSED, not in DE-12 v4: optional closed-list feedback, never text.",
    )

    @model_validator(mode="before")
    @classmethod
    def _no_personal_data(cls, data: Any) -> Any:
        if isinstance(data, dict):
            found = sorted(FORBIDDEN_PROPERTY_NAMES & set(data))
            if found:
                raise ValueError(f"properties may not carry personal data or text: {found}")
        return data


class RatingEvent(_Model):
    """One DE-12 `skill_rated` row: the envelope of `analytics.events` and its properties."""

    event_id: UUID = Field(description="Made by the producer; a repeat is a duplicate.")
    event_name: Literal["skill_rated"]
    schema_version: Literal[1]
    occurred_at: UtcDatetime
    received_at: UtcDatetime | None = None
    producer: Literal["frontend", "backend", "worker", "data"]
    source: Literal["api", "worker"]
    platform: Platform
    actor_key: Annotated[str, StringConstraints(min_length=1, max_length=128)] | None = Field(
        default=None, description="DE-12's anonymous key, or null."
    )
    properties: RatingProperties


class RequestLink(_Model):
    """Which skill version a request produced. Backend's export (BE-12); not in DE-12."""

    request_id: UUID
    skill: SkillName = Field(description="SkillSpec skill.name.")
    version: Version = Field(description="SkillSpec skill.version, e.g. 1.0.")


# ------------------------------------------------------------------ output


class InputSummary(_Model):
    ratings_sha256: str = Field(
        description="sha256 of the distinct rating events, canonical and sorted: the same data "
        "in any order gives the same hash."
    )
    requests_sha256: str = Field(description="sha256 of the distinct request links, sorted.")
    events_read: Count
    events_used: Count = Field(description="Events that went into the scores.")
    duplicates_dropped: Count = Field(description="Repeats of an event_id.")
    after_as_of: Count = Field(description="Events that occurred after as_of: left out.")
    unmatched_requests: Count = Field(description="Events whose request_id has no link.")
    superseded_by_same_actor: Count = Field(
        description="Older ratings of the same skill version by the same actor_key."
    )


class SkillSummary(_Model):
    skill: SkillName
    version: Version
    ratings_n: Count
    mean_rating: float
    rating_counts: dict[RatingValue, Count]
    by_platform: dict[Platform, Count] = Field(
        description="Informational only: how many of the used ratings came from each platform. "
        "No score or rank uses it; priorities are platform-agnostic."
    )
    priority: Score = Field(description="Overall dissatisfaction, weighted and shrunk by count.")
    insufficient_evidence: bool = Field(description="Fewer ratings than min_ratings.")


class Evidence(_Model):
    ratings_n: Count = Field(description="Ratings of this skill version that were used.")
    flagged_n: Count = Field(
        description="Ratings that named a category of this area (for `unspecified`: ratings "
        "at or below unspecified_max_rating that named no category)."
    )
    flagged_weight: Score = Field(description="Recency-weighted share of flagged ratings.")
    low_ratings_n: Count = Field(description="Flagged ratings of 1 or 2.")
    categories: dict[FeedbackCategory, Count]
    latest_occurred_at: UtcDatetime


class Priority(_Model):
    rank: Annotated[int, Field(ge=1)]
    skill: SkillName
    version: Version
    area: Area
    fields: list[str] = Field(
        description="SkillSpec fields to change first; empty when no field matches the area."
    )
    score: Score
    reason: str
    evidence: Evidence
    insufficient_evidence: bool


class PrioritiesFile(_Model):
    format_version: Literal["0.1"]
    as_of: UtcDatetime = Field(description="Given by the caller; ages are measured from it.")
    settings_version: str
    inputs: InputSummary
    skills: list[SkillSummary]
    priorities: list[Priority] = Field(
        description="Ranked rows, one per skill version and area. Platform-agnostic on purpose: "
        "ratings from every platform (Claude Code, Codex) are merged, because the optimizer "
        "mutates the SkillSpec, which is platform-independent. Platform-specific problems "
        "belong to the compilers (BE-09, AI-15)."
    )

    @field_validator("priorities")
    @classmethod
    def _ranked(cls, rows: list[Priority]) -> list[Priority]:
        if [r.rank for r in rows] != list(range(1, len(rows) + 1)):
            raise ValueError("priorities must be ranked 1..n in order")
        return rows


def json_schema() -> dict[str, Any]:
    schema = PrioritiesFile.model_json_schema(mode="validation")
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        **schema,
        "description": (
            "Optimizer priorities (contract A5 = B4, draft 0.1): which SkillSpec fields of "
            "which skill version user ratings say to improve first. Made by core.feedback "
            "(AI-24), read by the optimizer (AI-23). Priorities are platform-agnostic: ratings "
            "from Claude Code and Codex are merged into one row per skill version and area, and "
            "`by_platform` only counts. Per-platform priorities would be a minor version (an "
            "optional `platform` field on rows), added only if the ratings show the platforms "
            "diverge."
        ),
    }


def render_schema() -> str:
    return json.dumps(json_schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"

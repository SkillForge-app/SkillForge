"""Ratings -> optimizer priorities (AI-24, contract A5). Deterministic, offline, no model calls.

    events = load_events(Path("ratings.jsonl"))       # DE-12 skill_rated rows
    links = load_requests(Path("requests.jsonl"))     # request_id -> skill, version
    result = compute_priorities(events, links, as_of=datetime(2026, 11, 30, tzinfo=UTC))
    result.priorities[0]    # what to improve first: skill, version, area, SkillSpec fields

Every number comes from priorities.yaml, and `as_of` is given by the caller (never the clock),
so the same inputs and settings always give the same file. See docs/ai/ratings-priorities.md.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, TypeVar, get_args, get_origin

import yaml
from pydantic import BaseModel, Field, ValidationError, model_validator

from core.feedback.types import (
    AREAS,
    FEEDBACK_CATEGORIES,
    FORMAT_VERSION,
    PLATFORMS,
    RATING_VALUES,
    Area,
    Evidence,
    FeedbackCategory,
    FeedbackInputError,
    InputSummary,
    PrioritiesFile,
    Priority,
    RatingEvent,
    RequestLink,
    SkillSummary,
)
from core.llm.errors import ConfigError
from core.spec.models import SkillSpec, SpecModel

SETTINGS_PATH = Path(__file__).with_name("priorities.yaml")
DECIMALS = 6  # every score is rounded, so the file is byte-stable

M = TypeVar("M", bound=BaseModel)


# ------------------------------------------------------------------ settings


def spec_field_exists(path: str) -> bool:
    """True if `path` (e.g. `procedures[].steps`) names a field of the SkillSpec models (B1).

    `name[]` steps into the items of a list; every step but the last must be a model."""
    model: type[BaseModel] = SkillSpec
    parts = path.split(".")
    for i, part in enumerate(parts):
        name = part.removesuffix("[]")
        field = model.model_fields.get(name)
        if field is None:
            return False
        annotation: Any = field.annotation
        if part.endswith("[]"):
            if get_origin(annotation) is not list:
                return False
            (annotation,) = get_args(annotation)
        if i == len(parts) - 1:
            return True
        if not (isinstance(annotation, type) and issubclass(annotation, BaseModel)):
            return False
        model = annotation
    return False


class CategorySetting(SpecModel):
    area: Area
    severity: Annotated[float, Field(gt=0, le=1)]


class PrioritySettings(SpecModel):
    """priorities.yaml. Re-tuning is a data change with its own `version`."""

    version: str
    tuned_on: str
    half_life_days: Annotated[float, Field(gt=0)]
    prior_strength: Annotated[float, Field(ge=0)]
    floor: Annotated[float, Field(ge=0, le=1)]
    min_ratings: Annotated[int, Field(ge=1)]
    unspecified_severity: Annotated[float, Field(gt=0, le=1)]
    unspecified_max_rating: Annotated[int, Field(ge=1, le=4)]
    categories: dict[FeedbackCategory, CategorySetting]
    areas: dict[Area, list[str]]

    @model_validator(mode="after")
    def _complete(self) -> "PrioritySettings":
        if set(self.categories) != set(FEEDBACK_CATEGORIES):
            raise ValueError("`categories` must list every feedback category exactly once")
        if set(self.areas) != set(AREAS):
            raise ValueError("`areas` must list every area exactly once")
        if any(c.area == "unspecified" for c in self.categories.values()):
            raise ValueError("no category may map to `unspecified`")
        bad = sorted(p for paths in self.areas.values() for p in paths if not spec_field_exists(p))
        if bad:
            raise ValueError(f"not SkillSpec fields: {bad}")
        return self


@lru_cache(maxsize=4)
def load_settings(path: Path = SETTINGS_PATH) -> PrioritySettings:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return PrioritySettings.model_validate(data, strict=False)
    except ValidationError as exc:
        raise ConfigError(f"{path} is invalid: {exc.error_count()} errors") from exc


# ------------------------------------------------------------------ input files


def _describe(exc: ValidationError) -> str:
    # Locations and messages only: an input value could be personal data.
    return "; ".join(
        ".".join(str(p) for p in e["loc"]) + ": " + e["msg"]
        for e in exc.errors(include_input=False, include_url=False)
    )


def _load_jsonl(path: Path, model: type[M]) -> list[M]:
    rows: list[M] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rows.append(model.model_validate_json(line))
        except ValidationError as exc:
            raise FeedbackInputError(f"{path.name}:{lineno}: {_describe(exc)}") from None
    return rows


def load_events(path: Path) -> list[RatingEvent]:
    """Read a JSONL file of DE-12 `skill_rated` events (one JSON object per line)."""
    return _load_jsonl(path, RatingEvent)


def load_requests(path: Path) -> list[RequestLink]:
    """Read a JSONL file of request links (request_id, skill, version)."""
    return _load_jsonl(path, RequestLink)


def _canonical_sha256(rows: Iterable[BaseModel]) -> str:
    lines = sorted({json.dumps(r.model_dump(mode="json"), sort_keys=True) for r in rows})
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ scoring


@dataclass(frozen=True)
class _Rated:
    event: RatingEvent
    weight: float  # recency weight, 0 to 1
    dissatisfaction: float  # (5 - rating) / 4


def _round(x: float) -> float:
    return round(x, DECIMALS)


def _select(
    events: Sequence[RatingEvent], links: Sequence[RequestLink], as_of: datetime
) -> tuple[dict[tuple[str, str], list[RatingEvent]], dict[str, int]]:
    """Dedup, drop future and unmatched events, keep each actor's latest rating per version."""
    by_request: dict[str, RequestLink] = {}
    for link in links:
        known = by_request.setdefault(str(link.request_id), link)
        if known != link:
            raise FeedbackInputError(f"request {link.request_id} is linked to two skill versions")

    unique: dict[str, RatingEvent] = {}
    duplicates = 0
    for event in events:
        known_event = unique.get(str(event.event_id))
        if known_event is None:
            unique[str(event.event_id)] = event
        elif known_event != event:
            raise FeedbackInputError(f"event {event.event_id} appears with two contents")
        else:
            duplicates += 1

    after_as_of = unmatched = superseded = 0
    latest: dict[tuple[str, str, str], RatingEvent] = {}
    groups: dict[tuple[str, str], list[RatingEvent]] = {}
    for event in sorted(unique.values(), key=lambda e: str(e.event_id)):
        if event.occurred_at > as_of:
            after_as_of += 1
            continue
        linked = by_request.get(str(event.properties.request_id))
        if linked is None:
            unmatched += 1
            continue
        key = (linked.skill, linked.version)
        if event.actor_key is None:
            groups.setdefault(key, []).append(event)
            continue
        actor = (linked.skill, linked.version, event.actor_key)
        previous = latest.get(actor)
        if previous is not None:
            superseded += 1
            if (previous.occurred_at, str(previous.event_id)) > (
                event.occurred_at,
                str(event.event_id),
            ):
                continue
        latest[actor] = event
    for (skill, version, _), event in latest.items():
        groups.setdefault((skill, version), []).append(event)

    counts = {
        "duplicates_dropped": duplicates,
        "after_as_of": after_as_of,
        "unmatched_requests": unmatched,
        "superseded_by_same_actor": superseded,
    }
    return groups, counts


def _rate(events: list[RatingEvent], as_of: datetime, s: PrioritySettings) -> list[_Rated]:
    rated = []
    for e in sorted(events, key=lambda e: (e.occurred_at, str(e.event_id))):
        age_days = (as_of - e.occurred_at).total_seconds() / 86400
        weight = 0.5 ** (age_days / s.half_life_days)
        rated.append(_Rated(e, weight, (5 - e.properties.rating) / 4))
    return rated


def _area_contribution(r: _Rated, area: Area, s: PrioritySettings) -> float:
    """How much one rating says about one area: 0 if it does not point at it."""
    cats = r.event.properties.feedback_categories
    if area == "unspecified":
        if cats or r.event.properties.rating > s.unspecified_max_rating:
            return 0.0
        return r.weight * s.unspecified_severity * r.dissatisfaction
    severities = [s.categories[c].severity for c in cats if s.categories[c].area == area]
    if not severities:
        return 0.0
    return r.weight * max(severities) * max(r.dissatisfaction, s.floor)


def _reason(area: Area, flagged: list[_Rated], ratings_n: int, s: PrioritySettings) -> str:
    mean = sum(r.event.properties.rating for r in flagged) / len(flagged)
    if area == "unspecified":
        text = (
            f"{len(flagged)} of {ratings_n} ratings were {s.unspecified_max_rating} or lower and "
            f"named no category (mean {mean:.1f}); run the benchmark failure analysis"
        )
    else:
        cats = sorted(
            {
                c
                for r in flagged
                for c in r.event.properties.feedback_categories
                if s.categories[c].area == area
            }
        )
        text = f"{len(flagged)} of {ratings_n} ratings named {', '.join(cats)} (mean {mean:.1f})"
    if ratings_n < s.min_ratings:
        text += f"; fewer than {s.min_ratings} ratings, do not act on it yet"
    return text


def _score_version(
    skill: str, version: str, rated: list[_Rated], s: PrioritySettings
) -> tuple[SkillSummary, list[Priority]]:
    n_eff = sum(r.weight for r in rated)

    def share(total: float) -> float:
        # total / n_eff, shrunk by n_eff / (n_eff + prior_strength); 0 if every weight is 0
        return _round(total / (n_eff + s.prior_strength)) if n_eff > 0 else 0.0

    ratings_n = len(rated)
    insufficient = ratings_n < s.min_ratings
    values = Counter(str(r.event.properties.rating) for r in rated)
    platforms = Counter(r.event.platform for r in rated)
    summary = SkillSummary(
        skill=skill,
        version=version,
        ratings_n=ratings_n,
        mean_rating=_round(sum(r.event.properties.rating for r in rated) / ratings_n),
        rating_counts={v: values[v] for v in RATING_VALUES},
        by_platform={p: platforms[p] for p in PLATFORMS},
        priority=share(sum(r.weight * r.dissatisfaction for r in rated)),
        insufficient_evidence=insufficient,
    )
    rows = []
    for area in AREAS:
        contributions = [(r, _area_contribution(r, area, s)) for r in rated]
        flagged = [r for r, c in contributions if c > 0]
        if not flagged:
            continue
        cats = Counter(
            c
            for r in flagged
            for c in r.event.properties.feedback_categories
            if area != "unspecified" and s.categories[c].area == area
        )
        evidence = Evidence(
            ratings_n=ratings_n,
            flagged_n=len(flagged),
            flagged_weight=_round(sum(r.weight for r in flagged) / n_eff),
            low_ratings_n=sum(1 for r in flagged if r.event.properties.rating <= 2),
            categories=dict(sorted(cats.items())),
            latest_occurred_at=max(r.event.occurred_at for r in flagged),
        )
        rows.append(
            Priority(
                rank=1,  # set after the global sort
                skill=skill,
                version=version,
                area=area,
                fields=list(s.areas[area]),
                score=share(sum(c for _, c in contributions)),
                reason=_reason(area, flagged, ratings_n, s),
                evidence=evidence,
                insufficient_evidence=insufficient,
            )
        )
    return summary, rows


def compute_priorities(
    events: Sequence[RatingEvent],
    links: Sequence[RequestLink],
    *,
    as_of: datetime,
    settings: PrioritySettings | None = None,
) -> PrioritiesFile:
    """Turn rating events into ranked optimizer priorities (contract A5)."""
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    s = settings or load_settings()
    groups, counts = _select(events, links, as_of)

    skills: list[SkillSummary] = []
    rows: list[Priority] = []
    for (skill, version), group in sorted(groups.items()):
        summary, version_rows = _score_version(skill, version, _rate(group, as_of, s), s)
        skills.append(summary)
        rows.extend(version_rows)

    # Rows to act on first, then by score; ties are broken by name so the order is stable.
    skills.sort(key=lambda k: (k.insufficient_evidence, -k.priority, k.skill, k.version))
    rows.sort(key=lambda p: (p.insufficient_evidence, -p.score, p.skill, p.version, p.area))
    ranked = [p.model_copy(update={"rank": i}) for i, p in enumerate(rows, start=1)]

    return PrioritiesFile(
        format_version=FORMAT_VERSION,
        as_of=as_of,
        settings_version=s.version,
        inputs=InputSummary(
            ratings_sha256=_canonical_sha256(events),
            requests_sha256=_canonical_sha256(links),
            events_read=len(events),
            events_used=sum(len(g) for g in groups.values()),
            **counts,
        ),
        skills=skills,
        priorities=ranked,
    )


def render_priorities(result: PrioritiesFile) -> str:
    """The priorities file as written to disk: JSON, two-space indent, one final newline."""
    return json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"

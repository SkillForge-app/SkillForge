"""Load immutable AI-04 releases and optional human rubric labels for AI-16."""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from evaluation.benchmarks.dataset import (
    PromptRecord,
    RubricRecord,
    SkillRecord,
    verify_release,
)

Condition = Literal["with_skill", "without_skill"]
RecordT = TypeVar("RecordT", bound=BaseModel)
# Where one rubric decision of a calibration label came from: a person labelling the answer
# by hand ("human"), the second model's label where it agreed with the judge ("model"), or a
# person deciding an item the model and the judge disagreed on ("human_adjudicated").
LabelProvenance = Literal["human", "model", "human_adjudicated"]
LABEL_PROVENANCES: tuple[LabelProvenance, ...] = ("human", "model", "human_adjudicated")
# cross_labels.merge_labels' labels_source starts with this: "model:<model> + human ...".
MODEL_LABELS_SOURCE_PREFIX = "model:"


class CalibrationLabel(BaseModel):
    """Rubric scores for an exact, previously generated benchmark answer, with where each
    decision came from (`decision_provenance`). Only a decision whose provenance is "human" is
    a human label: a calibration passes only when every decision is (calibrate_judge)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt_id: str
    prompt: str = Field(min_length=1)
    condition: Condition
    answer: str = Field(min_length=1)
    rubric_scores: dict[str, bool] = Field(min_length=1)
    reviewer: str = Field(min_length=1)
    # Where the scores came from when they are not all one person's own labels
    # (evaluation.harness.cross_labels), e.g. "model:<model> + human adjudication (<name>)".
    labels_source: str | None = Field(default=None, min_length=1)
    # The rubric ids in `rubric_scores` that a person decided; the rest came from labels_source.
    human_decided: tuple[str, ...] = ()
    # Each scored rubric id's provenance. cross_labels.merge writes it; a file without it is
    # read as `decision_provenance` says.
    provenance: dict[str, LabelProvenance] | None = None

    @model_validator(mode="after")
    def provenance_is_consistent(self) -> "CalibrationLabel":
        scored = set(self.rubric_scores)
        unknown = set(self.human_decided) - scored
        if unknown:
            raise ValueError(f"human_decided names unscored rubric ids: {sorted(unknown)}")
        if len(self.human_decided) != len(set(self.human_decided)):
            raise ValueError("human_decided repeats a rubric id")
        if self.human_decided and self.labels_source is None:
            raise ValueError("human_decided needs labels_source (all scores are human otherwise)")
        if self.provenance is not None:
            if set(self.provenance) != scored:
                raise ValueError("provenance must name exactly the scored rubric ids")
            if self.labels_source is None and any(
                value != "human" for value in self.provenance.values()
            ):
                raise ValueError("a decision that is not human needs labels_source")
            person = {key for key, value in self.provenance.items() if value != "model"}
            if self.human_decided and set(self.human_decided) != person:
                raise ValueError("human_decided disagrees with provenance")
        elif (
            self.labels_source is not None
            and not self.labels_source.startswith(MODEL_LABELS_SOURCE_PREFIX)
            and set(self.human_decided) != scored
        ):
            raise ValueError(
                "labels_source names no model, so human_decided must list every scored rubric "
                "id (or give provenance)"
            )
        return self

    def decision_provenance(self) -> dict[str, LabelProvenance]:
        """Each rubric decision's provenance. Without `provenance`: no labels_source = a person
        labelled every item by hand; a "model:" labels_source = a cross_labels merge (the
        person-decided items adjudicated, the rest the model's); any other labels_source lists
        every item in human_decided (checked above), so all are a person's own labels."""
        if self.provenance is not None:
            return dict(self.provenance)
        if self.labels_source is not None and self.labels_source.startswith(
            MODEL_LABELS_SOURCE_PREFIX
        ):
            adjudicated = set(self.human_decided)
            return {
                rubric_id: "human_adjudicated" if rubric_id in adjudicated else "model"
                for rubric_id in self.rubric_scores
            }
        return dict.fromkeys(self.rubric_scores, "human")


def answers_sha256(answers: Iterable[tuple[str, str, str]]) -> str:
    """One hash for a set of exact answers: their (prompt id, condition, answer sha256) lines,
    sorted, so it is the same whether it is taken from a run or from labels of its answers."""
    lines = sorted("\t".join(answer) for answer in answers)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def label_answers_sha256(labels: Sequence[CalibrationLabel]) -> str:
    return answers_sha256(
        (
            label.prompt_id,
            label.condition,
            hashlib.sha256(label.answer.encode("utf-8")).hexdigest(),
        )
        for label in labels
    )


def labels_provenance(labels: Sequence[CalibrationLabel]) -> dict[str, Any]:
    """Counts of rubric decisions by provenance; kind "human" only when every one is a
    person's own label, "hybrid" otherwise. Plus the hash of the answers the labels score."""
    counts: Counter[str] = Counter()
    for label in labels:
        counts.update(label.decision_provenance().values())
    human_only = sum(counts.values()) > 0 and counts["human"] == sum(counts.values())
    return {
        "kind": "human" if human_only else "hybrid",
        "decisions": {provenance: counts[provenance] for provenance in LABEL_PROVENANCES},
        "answers_sha256": label_answers_sha256(labels),
    }


@dataclass(frozen=True)
class SkillBenchmark:
    dataset: str
    version: str
    dataset_sha256: str
    skill: SkillRecord
    prompts: tuple[PromptRecord, ...]
    rubric: tuple[RubricRecord, ...]


def _read_jsonl(path: Path, model: type[RecordT]) -> Iterator[RecordT]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    for line_number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            yield model.model_validate_json(line)
        except ValidationError as exc:
            raise ValueError(f"invalid record in {path.name}:{line_number}: {exc}") from exc


def load_skill(release_dir: Path, skill_name: str) -> SkillBenchmark:
    """Load one skill's test prompts and rubric after verifying release integrity."""
    manifest_path = release_dir / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read release manifest at {manifest_path}: {exc}") from exc

    issues = verify_release(release_dir)
    if issues:
        raise ValueError(
            "benchmark release failed integrity verification: "
            + "; ".join(str(issue) for issue in issues)
        )

    skills = [
        record
        for record in _read_jsonl(release_dir / "skills.jsonl", SkillRecord)
        if record.name == skill_name
    ]
    if len(skills) != 1:
        raise ValueError(f"expected exactly one skill named {skill_name!r}, found {len(skills)}")
    prompts = tuple(
        record
        for record in _read_jsonl(release_dir / "prompts.jsonl", PromptRecord)
        if record.skill == skill_name and record.kind == "test"
    )
    rubric = tuple(
        record
        for record in _read_jsonl(release_dir / "rubrics.jsonl", RubricRecord)
        if record.skill == skill_name
    )
    if not prompts:
        raise ValueError(f"skill {skill_name!r} has no test prompts in the release")
    if not rubric:
        raise ValueError(f"skill {skill_name!r} has no rubric items in the release")

    return SkillBenchmark(
        dataset=manifest["dataset"],
        version=manifest["version"],
        dataset_sha256=manifest["dataset_sha256"],
        skill=skills[0],
        prompts=prompts,
        rubric=rubric,
    )


def load_calibration(path: Path) -> tuple[CalibrationLabel, ...]:
    """Read calibration labels from JSONL without modifying the immutable benchmark."""
    records = tuple(_read_jsonl(path, CalibrationLabel))
    if not records:
        raise ValueError(f"human calibration file is empty: {path}")
    keys = [
        (
            row.prompt_id,
            row.condition,
            hashlib.sha256(row.answer.encode("utf-8")).hexdigest(),
            row.reviewer,
        )
        for row in records
    ]
    if len(keys) != len(set(keys)):
        raise ValueError(f"human calibration file contains duplicate labels: {path}")
    return records

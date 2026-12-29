"""AI-16 judge calibration (E21) in AI-25's tracked-run format: per-arm counts only, re-scored
with calibrate_judge's rule, and its report's .md rendered from its .json."""

import asyncio
import hashlib
import json
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from typing import Any, TypeVar

import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel

from core.llm import load_prompt, use_fake
from core.llm.errors import LLMUnavailable
from evaluation.harness.__main__ import main as harness_main
from evaluation.harness.calibration_report import CalibrationReport, render_markdown
from evaluation.harness.data import CalibrationLabel, SkillBenchmark, labels_provenance, load_skill
from evaluation.harness.evaluate import calibrate_judge, calibration_status
from evaluation.reproduce.check import repo_root
from evaluation.reproduce.registry import AI_DIR
from evaluation.reproduce.rescore import _calibration_report, known_ids
from evaluation.reproduce.track import TrackError, bad_fields, calibration_lines, canonical

T = TypeVar("T", bound=BaseModel)
REPO = repo_root(AI_DIR)
RELEASE = Path(AI_DIR) / "evaluation" / "benchmarks" / "seed" / "releases" / "1.0.0"
SECRET = "SECRET ANSWER TEXT"


class JudgeGateway:
    """The judge passes an item when hash(answer, item) is even; `down` answers fail."""

    def __init__(self, down: frozenset[str] = frozenset()) -> None:
        self.down = down

    async def complete(
        self,
        prompt_id: str,
        inputs: Mapping[str, Any],
        output_model: type[T],
        *,
        model_role: str | None = None,
    ) -> T:
        load_prompt(prompt_id).render(inputs)
        if inputs["answer"] in self.down:
            raise LLMUnavailable("down")
        scores = [
            {"rubric_id": item["id"], "passed": _bit(inputs["answer"], item["id"]),
             "rationale": SECRET}
            for item in json.loads(inputs["rubric"])
        ]  # fmt: skip
        return output_model.model_validate({"scores": scores})

    async def embed(self, texts: Sequence[str], *, model_role: str = "embedding") -> Any:
        raise NotImplementedError


def _bit(answer: str, rubric_id: str) -> bool:
    return hashlib.sha256(f"{answer}|{rubric_id}".encode()).digest()[0] % 2 == 0


def _bench() -> SkillBenchmark:
    return load_skill(RELEASE, "review-nda")


def _labels(bench: SkillBenchmark, flip: int) -> list[CalibrationLabel]:
    """16 labels (8 prompts x 2 arms): the judge's own bit, flipped on the first `flip` items."""
    labels, flipped = [], 0
    for prompt in bench.prompts:
        for arm in ("with_skill", "without_skill"):
            answer = f"{SECRET} {prompt.id} {arm}"
            scores = {}
            for item in bench.rubric:
                value = _bit(answer, item.id)
                if flipped < flip:
                    value, flipped = not value, flipped + 1
                scores[item.id] = value
            labels.append(
                CalibrationLabel(
                    prompt_id=prompt.id,
                    prompt=prompt.text,
                    condition=arm,
                    answer=answer,
                    rubric_scores=scores,
                    reviewer="reviewer-a",
                )  # fmt: skip
            )
    return labels


def _calibrate(labels: list[CalibrationLabel], down: frozenset[str] = frozenset()) -> Any:
    with use_fake(JudgeGateway(down)):  # type: ignore[arg-type]
        return asyncio.run(calibrate_judge(_bench(), labels, live=False, concurrency=1))


@pytest.fixture(autouse=True)
def fake_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "fake")


@pytest.mark.parametrize(
    ("flip", "down"),
    [(0, 0), (22, 0), (23, 0), (0, 1)],  # all match; 90/112 passes; 89/112 fails; a call fails
)
def test_the_rescore_from_counts_matches_calibrate_judge(flip: int, down: int) -> None:
    labels = _labels(_bench(), flip)
    result, rows = _calibrate(labels, frozenset(label.answer for label in labels[:down]))
    lines = calibration_lines(rows, known_ids(REPO, "HEAD"))
    got = _calibration_report(lines, REPO, "HEAD")

    want = asdict(result)
    del want["cohen_kappa"]  # needs the labels: listed in the entry's not_recomputable
    assert got == {"status": calibration_status(result), "result": want}
    assert result.passed is (flip <= 22 and not down)


def test_the_tracked_lines_hold_counts_and_never_a_label_rubric_id_or_text() -> None:
    labels = _labels(_bench(), 5)
    _, rows = _calibrate(labels, frozenset({labels[3].answer}))
    lines = calibration_lines(rows, known_ids(REPO, "HEAD"))
    text = canonical(lines)

    assert len(lines) == 8 and bad_fields(lines, known_ids(REPO, "HEAD")) == []
    for hidden in (SECRET, "/r-", "passed", "human", "rationale", 'match"'):
        assert hidden not in text
    second = lines[1]["predicted"]  # labels[3] is tp-2 without_skill: its 7 calls failed
    assert second["without_skill_judge_failed"] == 7 and second["without_skill_matches"] == 0
    assert lines[1]["error"] == "provider_error"
    assert sum(line["predicted"]["with_skill_decisions"] for line in lines) == 56


def test_two_reviewers_on_one_decision_or_counts_that_cannot_be_are_refused() -> None:
    _, rows = _calibrate(_labels(_bench(), 0))
    with pytest.raises(TrackError, match="twice"):
        calibration_lines([*rows, {**rows[0], "reviewer": "reviewer-b"}], known_ids(REPO, "HEAD"))
    lines = calibration_lines(rows, known_ids(REPO, "HEAD"))
    lines[0]["predicted"]["with_skill_matches"] = 8  # more matches than decisions
    with pytest.raises(TrackError, match="cannot be"):
        _calibration_report(lines, REPO, "HEAD")


def test_calibrate_writes_a_markdown_that_its_json_renders_to(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    labels = tmp_path / "labels.jsonl"
    labels.write_text(
        "".join(label.model_dump_json() + "\n" for label in _labels(_bench(), 0)),
        encoding="utf-8",
    )
    out = tmp_path / "calibration"
    with use_fake(JudgeGateway()):  # type: ignore[arg-type]
        code = harness_main(
            ["calibrate", "--release", str(RELEASE), "--skill", "review-nda"]
            + ["--labels", str(labels), "--concurrency", "1", "--out", str(out)]
        )
    report = json.loads((out / "calibration.json").read_text(encoding="utf-8"))

    assert code == 0
    md = (out / "calibration.md").read_text(encoding="utf-8")
    assert md == render_markdown(CalibrationReport(**report))
    assert "100.0% (112/112 rubric decisions); gate PASSED" in md
    assert SECRET not in md


def test_the_rescore_of_a_hybrid_label_set_matches_calibrate_judge_too() -> None:
    """Merged labels (model + adjudicated): calibrate_judge never passes them, and the re-score
    from counts, given the report's labels_provenance, gives the same status and result."""
    labels = [
        label.model_copy(
            update={
                "labels_source": "model:x + human adjudication (A)",
                "reviewer": "model:x + human adjudication (A)",
            }
        )
        for label in _labels(_bench(), 0)
    ]
    result, rows = _calibrate(labels)
    provenance = labels_provenance(labels)
    lines = calibration_lines(rows, known_ids(REPO, "HEAD"))
    got = _calibration_report(lines, REPO, "HEAD", provenance)

    want = asdict(result)
    del want["cohen_kappa"]
    assert result.agreement == 1.0 and result.passed is False
    assert got == {"status": calibration_status(result, provenance["kind"]), "result": want}
    assert got["status"] == "hybrid_labels"


def test_e21_records_fully_human_labels_and_still_passes() -> None:
    """E21 (Yousef's 112 hand labels): its report records every decision as human, and its
    tracked counts re-score to passed under the human-only rule."""
    path = Path(AI_DIR) / "evaluation" / "harness" / "reports"
    report = json.loads(
        (path / "calibration-review-nda-2026-12-19.json").read_text(encoding="utf-8")
    )
    assert report["labels_provenance"]["kind"] == "human"
    assert report["labels_provenance"]["decisions"] == {
        "human": 112,
        "model": 0,
        "human_adjudicated": 0,
    }
    run = path / "runs" / "20261219T003348001173Z-calibration" / "predictions.jsonl"
    lines = [json.loads(line) for line in run.read_text(encoding="utf-8").splitlines()]
    got = _calibration_report(lines, REPO, "HEAD", report["labels_provenance"])
    assert got["status"] == report["status"] == "passed"
    assert (got["result"]["matches"], got["result"]["n"]) == (90, 112)


def _e21_report() -> dict[str, Any]:
    """E21's report as calibrate wrote it: without `run`, AI-25's tracked-run pointer, which
    tracking adds (twins.py drops it the same way)."""
    path = Path(AI_DIR) / "evaluation" / "harness" / "reports"
    report: dict[str, Any] = json.loads(
        (path / "calibration-review-nda-2026-12-19.json").read_text(encoding="utf-8")
    )
    del report["run"]
    return report


def test_agreement_is_called_judge_human_only_when_every_label_is_human() -> None:
    """Yousef (#159): a calibration whose labels are not all human must not call its metric
    judge-human agreement, in the JSON (agreement_label) or the Markdown."""
    human = _e21_report()  # written before agreement_label: the name follows labels_provenance
    assert "agreement_label" not in human
    assert "- Judge-human agreement: 80.4% (90/112" in render_markdown(CalibrationReport(**human))

    hybrid = deepcopy(human)
    hybrid["status"] = "hybrid_labels"
    hybrid["labels_provenance"]["kind"] = "hybrid"
    hybrid["labels_provenance"]["decisions"] = {"human": 89, "model": 0, "human_adjudicated": 23}
    for report in (hybrid, hybrid | {"agreement_label": "Label agreement (not all human)"}):
        md = render_markdown(CalibrationReport(**report))
        assert "- Label agreement (not all human): 80.4% (90/112" in md
        assert "judge-human" not in md.lower()

    with pytest.raises(ValueError, match="does not match labels_provenance"):
        render_markdown(CalibrationReport(**hybrid | {"agreement_label": "Judge-human agreement"}))


def test_schema_ties_agreement_label_to_labels_provenance() -> None:
    validator = Draft202012Validator(
        json.loads(
            (Path(AI_DIR) / "evaluation" / "harness" / "report.schema.json").read_text(
                encoding="utf-8"
            )
        )
    )
    human = _e21_report()
    hybrid = deepcopy(human)
    hybrid["status"] = "hybrid_labels"
    hybrid["labels_provenance"]["kind"] = "hybrid"
    judge_human = {"agreement_label": "Judge-human agreement"}
    not_all_human = {"agreement_label": "Label agreement (not all human)"}

    assert validator.is_valid(human)  # older reports: no agreement_label
    assert validator.is_valid(human | judge_human)
    assert validator.is_valid(hybrid | not_all_human)
    assert not validator.is_valid(hybrid | judge_human)
    assert not validator.is_valid(human | not_all_human)

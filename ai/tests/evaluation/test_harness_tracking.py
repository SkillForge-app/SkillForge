"""AI-16 harness runs in AI-25's tracked-run format: id-only lines, re-scored by the harness."""

import json
from pathlib import Path
from typing import Any

import pytest

from evaluation.benchmarks.dataset import RubricRecord
from evaluation.harness.evaluate import (
    ArmResult,
    JudgeResult,
    PromptResult,
    RubricScore,
    RunResult,
    compute_metrics,
)
from evaluation.harness.ledger import CallTrace
from evaluation.reproduce.check import repo_root
from evaluation.reproduce.registry import AI_DIR
from evaluation.reproduce.rescore import _harness_report, harness_labels, known_ids
from evaluation.reproduce.track import TrackError, bad_fields, convert_line

REPO = repo_root(AI_DIR)
SECRET = "SECRET ANSWER TEXT"
TRACE = CallTrace(model="openrouter/x", fallback=0, attempts=1, cost_usd=0.01)


def _rubric() -> list[RubricRecord]:
    _, rubrics = harness_labels(REPO, "HEAD")
    return [RubricRecord.model_validate(json.loads(line)) for line in rubrics["review-nda"]]


def _row(
    prompt_id: str, decisions: dict[str, dict[str, Any]] | None, **extra: Any
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "record_type": "prediction",
        "status": "completed" if decisions else "failed",
        "prompt_id": prompt_id,
        "error": None if decisions else "BudgetExceeded",
        "error_code": None if decisions else "budget_exceeded",
        "latency_ms": 12.5,
    }
    if decisions:
        row["arms"] = {
            arm: {
                "answer": SECRET,
                "answer_sha256": "0" * 64,
                "scores": [
                    {"rubric_id": rid, "passed": ok, "rationale": SECRET}
                    for rid, ok in scores.items()
                ],
                "answered_by": {"answer": TRACE.as_json(), "judge": TRACE.as_json()},
            }
            for arm, scores in decisions.items()
        }
    row.update(extra)
    return row


def _decisions(passed_with: int, passed_without: int) -> dict[str, dict[str, bool]]:
    ids = [item.id for item in _rubric()]
    return {
        "with_skill": {rid: i < passed_with for i, rid in enumerate(ids)},
        "without_skill": {rid: i < passed_without for i, rid in enumerate(ids)},
    }


def test_a_prompt_keeps_only_rubric_ids_never_text() -> None:
    known = known_ids(REPO, "HEAD")
    line = convert_line(_row("review-nda/tp-1", _decisions(4, 2)), known)
    assert line["id"] == "harness_review_nda:review-nda/tp-1"
    assert line["expected"] == {} and line["error"] is None
    assert len(line["predicted"]["with_skill_passed"]) == 4
    assert SECRET not in json.dumps(line) and "openrouter" not in json.dumps(line)
    assert bad_fields([line], known) == []


def test_a_failed_prompt_keeps_its_error_class_and_no_decisions() -> None:
    line = convert_line(_row("review-nda/tp-2", None), known_ids(REPO, "HEAD"))
    assert line["error"] == "budget"
    assert set(line["predicted"].values()) == {None}


@pytest.mark.parametrize(
    "row",
    [
        _row("review-nda/tp-1", {"with_skill": {SECRET: True}, "without_skill": {}}),
        _row("review-nda/not-a-test-prompt", None),
        _row(SECRET, None),
        _row("review-nda/tp-1", {"with_skill": {"review-nda/r-1": 1}, "without_skill": {}}),
    ],
)
def test_text_or_an_unknown_id_is_refused_and_never_echoed(row: dict[str, Any]) -> None:
    with pytest.raises(TrackError) as caught:
        convert_line(row, known_ids(REPO, "HEAD"))
    assert SECRET not in str(caught.value)


def _results(rows: list[tuple[str, dict[str, dict[str, bool]] | None]]) -> list[RunResult]:
    out = []
    for prompt_id, decisions in rows:
        if decisions is None:
            out.append(RunResult(prompt_id, None, "BudgetExceeded", 1.0))
            continue
        arms = [
            ArmResult(
                arm,
                SECRET,
                "0" * 64,
                JudgeResult(
                    scores=[
                        RubricScore(rubric_id=rid, passed=ok, rationale=SECRET)
                        for rid, ok in decisions[arm].items()
                    ]
                ),
                TRACE,
                TRACE,
            )
            for arm in ("with_skill", "without_skill")
        ]
        out.append(RunResult(prompt_id, PromptResult(prompt_id, *arms), None, 1.0))
    return out


def test_the_rescore_matches_the_harness_metrics_of_the_full_run() -> None:
    plan = [
        ("review-nda/tp-1", _decisions(5, 1)),
        ("review-nda/tp-2", _decisions(7, 3)),
        ("review-nda/tp-3", None),
    ]
    want = compute_metrics(_results(plan), _rubric())
    known = known_ids(REPO, "HEAD")
    lines = [convert_line(_row(pid, d), known) for pid, d in plan]
    got = _harness_report(lines, REPO, "HEAD")
    assert got["status"] == "completed_with_errors"
    assert got["metrics"] == {**want, "errors": {"budget": 1}}
    assert want["errors"] == {"budget_exceeded": 1}


def test_a_decision_outside_the_release_rubric_is_refused() -> None:
    line = convert_line(_row("review-nda/tp-1", _decisions(3, 3)), known_ids(REPO, "HEAD"))
    line["predicted"]["with_skill_passed"] = ["review-nda/r-99"]
    with pytest.raises(TrackError):
        _harness_report([line], REPO, "HEAD")


def test_the_committed_harness_run_is_one_skill_with_no_text() -> None:
    folder = Path(AI_DIR) / "evaluation" / "harness" / "reports" / "runs"
    for path in folder.glob("*/predictions.jsonl"):
        text = path.read_text(encoding="utf-8")
        assert "rationale" not in text and "answer" not in text and "openrouter" not in text

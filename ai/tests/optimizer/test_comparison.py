"""Offline report comparison tests for AI-23."""

from typing import Any

import pytest

from evaluation.harness.comparison import ReportComparisonError, compare_reports


def report(*, instructions_hash: str, live: bool = True) -> dict[str, Any]:
    return {
        "report_type": "benchmark",
        "status": "completed",
        "live": live,
        "dataset": "skillforge-seed-benchmark",
        "dataset_version": "1.0.0",
        "dataset_sha256": "a" * 64,
        "skill": "ai-engineer",
        "skill_instructions_sha256": instructions_hash,
        "review_status": "reviewed",
        "prompts": {"evaluation/answer": 2, "evaluation/judge": 1},
        "models": {"answer": "answer-model", "judge": "judge-model"},
        "metrics": {
            "n": 8,
            "completed": 8,
            "with_skill": {"pass_rate": 0.75, "critical_pass_rate": 0.8},
            "without_skill": {"pass_rate": 0.5, "critical_pass_rate": 0.6},
        },
    }


def calibration_report(*, status: str = "passed") -> dict[str, Any]:
    return {
        "report_type": "calibration",
        "status": status,
        "live": True,
        "dataset": "skillforge-seed-benchmark",
        "dataset_version": "1.0.0",
        "dataset_sha256": "a" * 64,
        "skill": "ai-engineer",
        "judge_model": "judge-model",
        "judge_prompt_version": 1,
    }


def test_compare_reports_returns_deltas_for_matching_experiments() -> None:
    baseline = report(instructions_hash="b" * 64)
    candidate = report(instructions_hash="c" * 64)
    candidate["metrics"]["with_skill"]["pass_rate"] = 0.875
    candidate["metrics"]["with_skill"]["critical_pass_rate"] = 1.0

    comparison = compare_reports(
        baseline, candidate, calibration=calibration_report()
    )

    assert comparison["status"] == "evidence_ready"
    assert comparison["rates"]["with_skill_pass_rate"] == {
        "baseline": 0.75,
        "candidate": 0.875,
        "delta": 0.125,
    }
    assert comparison["rates"]["with_skill_critical_pass_rate"]["delta"] == pytest.approx(0.2)
    assert comparison["baseline_instructions_sha256"] == "b" * 64
    assert comparison["candidate_instructions_sha256"] == "c" * 64


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("dataset_sha256", "d" * 64),
        ("skill", "review-nda"),
        ("models", {"answer": "different", "judge": "judge-model"}),
        ("prompts", {"evaluation/answer": 3, "evaluation/judge": 1}),
        ("live", False),
    ],
)
def test_compare_reports_rejects_mismatched_experiment_identity(
    field: str, value: Any
) -> None:
    baseline = report(instructions_hash="b" * 64)
    candidate = report(instructions_hash="c" * 64)
    candidate[field] = value

    with pytest.raises(ReportComparisonError, match=f"reports differ in {field}"):
        compare_reports(baseline, candidate)


def test_compare_reports_marks_fake_or_uncalibrated_runs_as_raw_metrics() -> None:
    baseline = report(instructions_hash="b" * 64, live=False)
    candidate = report(instructions_hash="c" * 64, live=False)

    comparison = compare_reports(baseline, candidate)

    assert comparison["status"] == "raw_metrics_only"
    assert "does not establish" in comparison["interpretation"]


def test_compare_reports_rejects_incomplete_runs() -> None:
    baseline = report(instructions_hash="b" * 64)
    candidate = report(instructions_hash="c" * 64)
    candidate["status"] = "completed_with_errors"

    with pytest.raises(ReportComparisonError, match="both reports must have status=completed"):
        compare_reports(baseline, candidate)


def test_compare_reports_rejects_missing_rates() -> None:
    baseline = report(instructions_hash="b" * 64)
    candidate = report(instructions_hash="c" * 64)
    del candidate["metrics"]["with_skill"]["pass_rate"]

    with pytest.raises(ReportComparisonError, match="missing metrics.with_skill.pass_rate"):
        compare_reports(baseline, candidate)


def test_compare_reports_does_not_accept_mismatched_calibration() -> None:
    baseline = report(instructions_hash="b" * 64)
    candidate = report(instructions_hash="c" * 64)
    calibration = calibration_report()
    calibration["judge_model"] = "other-judge"

    comparison = compare_reports(baseline, candidate, calibration=calibration)

    assert comparison["status"] == "raw_metrics_only"


def test_compare_reports_requires_matching_calibration_prompt_version() -> None:
    baseline = report(instructions_hash="b" * 64)
    candidate = report(instructions_hash="c" * 64)
    calibration = calibration_report()
    calibration["judge_prompt_version"] = 2

    comparison = compare_reports(baseline, candidate, calibration=calibration)

    assert comparison["status"] == "raw_metrics_only"

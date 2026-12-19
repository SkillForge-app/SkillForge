"""Offline report comparison tests for AI-23."""

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from evaluation.harness.comparison import ReportComparisonError, compare_reports, publish_gate

PROMPT_IDS = [f"ai-engineer/test-{index}" for index in range(1, 9)]
CRITICAL_ID = "ai-engineer/critical"


def critical_results(passed_count: int) -> dict[str, Any]:
    return {
        prompt_id: {
            "with_skill": {CRITICAL_ID: index < passed_count},
            "without_skill": {CRITICAL_ID: index < 4},
        }
        for index, prompt_id in enumerate(PROMPT_IDS)
    }


def report(
    *,
    instructions_hash: str,
    live: bool = True,
    with_skill_rate: float = 0.75,
    without_skill_rate: float = 0.5,
    critical_passed: int = 6,
) -> dict[str, Any]:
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
        "prompt_limit": 0,
        "prompt_ids": PROMPT_IDS.copy(),
        "prompts": {"evaluation/answer": 2, "evaluation/judge": 1},
        "models": {"answer": "answer-model", "judge": "judge-model"},
        "metrics": {
            "n": 8,
            "completed": 8,
            "errors": {},
            "critical_items_by_prompt": critical_results(critical_passed),
            "with_skill": {
                "pass_rate": with_skill_rate,
                "critical_pass_rate": critical_passed / 8,
            },
            "without_skill": {"pass_rate": without_skill_rate, "critical_pass_rate": 0.5},
        },
        "usage": {"errors": 0},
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
        "result": {
            "passed": status == "passed",
            "labels": 16,
            "minimum_labels": 16,
            "agreement": 0.9 if status == "passed" else 0.5,
            "threshold": 0.8,
        },
        "usage": {"errors": 0},
    }


def eligible_pair() -> tuple[dict[str, Any], dict[str, Any]]:
    baseline = report(instructions_hash="b" * 64)
    candidate = report(
        instructions_hash="c" * 64,
        with_skill_rate=0.875,
        critical_passed=8,
    )
    return baseline, candidate


def test_compare_reports_applies_skill_effect_and_critical_item_gates() -> None:
    baseline, candidate = eligible_pair()

    comparison = compare_reports(baseline, candidate, calibration=calibration_report())

    assert comparison["status"] == "candidate_eligible"
    assert comparison["reasons"] == []
    assert comparison["evidence_ready"] is True
    assert comparison["criteria"]["skill_effect_delta"] == pytest.approx(0.125)
    assert comparison["criteria"]["passed"] is True
    assert comparison["criteria"]["candidate_with_skill_pass_rate"] == pytest.approx(0.875)
    assert comparison["criteria"]["candidate_skill_uplift"] == pytest.approx(0.375)
    assert comparison["criteria"]["critical_items"] == [
        {
            "rubric_id": CRITICAL_ID,
            "baseline_passed_prompts": 6,
            "candidate_passed_prompts": 8,
            "delta_passed_prompts": 2,
            "candidate_pass_rate": 1.0,
            "candidate_meets_100_percent": True,
            "non_regressed": True,
        }
    ]
    assert comparison["rates"]["with_skill_pass_rate"] == {
        "baseline": 0.75,
        "candidate": 0.875,
        "delta": 0.125,
    }
    assert comparison["baseline_instructions_sha256"] == "b" * 64
    assert comparison["candidate_instructions_sha256"] == "c" * 64


def test_publish_gate_allows_first_publication_without_a_baseline() -> None:
    candidate = report(
        instructions_hash="c" * 64,
        with_skill_rate=0.875,
        without_skill_rate=0.5,
        critical_passed=8,
    )

    result = publish_gate(candidate, calibration=calibration_report())

    assert result["report_type"] == "optimizer_publish_gate"
    assert result["status"] == "candidate_eligible"
    assert result["reasons"] == []
    assert result["criteria"]["passed"] is True
    assert result["criteria"]["candidate_with_skill_pass_rate"] == pytest.approx(0.875)
    assert result["criteria"]["candidate_skill_uplift"] == pytest.approx(0.375)
    result["provenance"] = {
        "code": {"code_commit": "a" * 40, "working_tree_dirty": False},
        "report": {"name": "candidate.json", "sha256": "b" * 64},
        "calibration_report": {"name": "calibration.json", "sha256": "c" * 64},
    }
    schema_path = (
        Path(__file__).resolve().parents[2] / "evaluation" / "harness" / "report.schema.json"
    )
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    assert validator.is_valid(result)


def test_publish_gate_fails_closed_when_an_arm_is_missing() -> None:
    candidate = report(instructions_hash="c" * 64, critical_passed=8)
    del candidate["metrics"]["critical_items_by_prompt"][PROMPT_IDS[0]]["without_skill"]

    result = publish_gate(candidate, calibration=calibration_report())

    assert result["status"] == "publish_blocked"
    assert "benchmark_incomplete" in [reason["code"] for reason in result["reasons"]]


def test_comparison_output_with_provenance_matches_report_schema() -> None:
    baseline, candidate = eligible_pair()
    result = compare_reports(baseline, candidate, calibration=calibration_report())
    result["provenance"] = {
        "code": {"code_commit": "a" * 40, "working_tree_dirty": True},
        "baseline_report": {"name": "baseline.json", "sha256": "b" * 64},
        "candidate_report": {"name": "candidate.json", "sha256": "c" * 64},
        "calibration_report": None,
    }
    schema_path = (
        Path(__file__).resolve().parents[2] / "evaluation" / "harness" / "report.schema.json"
    )
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)

    assert validator.is_valid(result)


@pytest.mark.parametrize(
    ("result_updates", "usage", "expected_reason"),
    [
        ({"labels": 15}, {"errors": 0}, "calibration_labels_insufficient"),
        ({"passed": False}, {"errors": 0}, "calibration_result_not_passed"),
        ({"agreement": 1.01}, {"errors": 0}, "calibration_result_not_passed"),
        ({}, {"errors": 1}, "calibration_calls_failed"),
    ],
)
def test_calibration_evidence_must_meet_label_and_agreement_gates(
    result_updates: dict[str, Any], usage: dict[str, int], expected_reason: str
) -> None:
    baseline, candidate = eligible_pair()
    calibration = calibration_report()
    calibration["result"].update(result_updates)
    calibration["usage"] = usage

    comparison = compare_reports(baseline, candidate, calibration=calibration)

    assert comparison["status"] == "evidence_pending"
    assert expected_reason in [reason["code"] for reason in comparison["reasons"]]


def test_exact_four_percentage_point_skill_effect_passes() -> None:
    baseline = report(instructions_hash="b" * 64)
    candidate = report(
        instructions_hash="c" * 64,
        with_skill_rate=0.8,
        without_skill_rate=0.51,
        critical_passed=8,
    )

    comparison = compare_reports(baseline, candidate, calibration=calibration_report())

    assert comparison["criteria"]["skill_effect_delta"] == pytest.approx(0.04)
    assert comparison["status"] == "candidate_eligible"


def test_candidate_retains_baseline_when_net_skill_effect_is_below_threshold() -> None:
    baseline = report(instructions_hash="b" * 64)
    candidate = report(
        instructions_hash="c" * 64,
        with_skill_rate=0.8,
        without_skill_rate=0.6,
        critical_passed=8,
    )

    comparison = compare_reports(baseline, candidate, calibration=calibration_report())

    assert comparison["status"] == "baseline_retained"
    assert comparison["reasons"] == [
        {
            "code": "skill_effect_below_threshold",
            "observed": pytest.approx(-0.05),
            "required": 0.04,
        }
    ]


def test_one_fewer_pass_on_any_critical_item_retains_baseline() -> None:
    baseline = report(instructions_hash="b" * 64)
    candidate = report(
        instructions_hash="c" * 64,
        with_skill_rate=0.9,
        critical_passed=5,
    )

    comparison = compare_reports(baseline, candidate, calibration=calibration_report())

    assert comparison["status"] == "baseline_retained"
    critical_reason = next(
        reason for reason in comparison["reasons"] if reason["code"] == "critical_item_regressed"
    )
    assert critical_reason == {
        "code": "critical_item_regressed",
        "rubric_id": CRITICAL_ID,
        "baseline_passed_prompts": 6,
        "candidate_passed_prompts": 5,
    }


def test_critical_items_are_compared_independently() -> None:
    baseline = report(instructions_hash="b" * 64)
    candidate = report(
        instructions_hash="c" * 64,
        with_skill_rate=0.9,
        critical_passed=6,
    )
    second_id = "ai-engineer/critical-2"
    for index, prompt_id in enumerate(PROMPT_IDS):
        baseline["metrics"]["critical_items_by_prompt"][prompt_id]["with_skill"][second_id] = (
            index < 4
        )
        baseline["metrics"]["critical_items_by_prompt"][prompt_id]["without_skill"][second_id] = (
            index < 4
        )
        candidate["metrics"]["critical_items_by_prompt"][prompt_id]["with_skill"][second_id] = (
            index < 3
        )
        candidate["metrics"]["critical_items_by_prompt"][prompt_id]["without_skill"][second_id] = (
            index < 4
        )
    baseline["metrics"]["with_skill"]["critical_pass_rate"] = 10 / 16
    candidate["metrics"]["with_skill"]["critical_pass_rate"] = 9 / 16
    baseline["metrics"]["without_skill"]["critical_pass_rate"] = 8 / 16
    candidate["metrics"]["without_skill"]["critical_pass_rate"] = 8 / 16

    comparison = compare_reports(baseline, candidate, calibration=calibration_report())

    assert comparison["status"] == "baseline_retained"
    regressed = [
        reason["rubric_id"]
        for reason in comparison["reasons"]
        if reason["code"] == "critical_item_regressed"
    ]
    assert regressed == [second_id]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("dataset_sha256", "d" * 64),
        ("skill", "review-nda"),
        ("models", {"answer": "different", "judge": "judge-model"}),
        ("prompts", {"evaluation/answer": 3, "evaluation/judge": 1}),
        ("prompt_ids", [f"other/test-{index}" for index in range(1, 9)]),
        ("live", False),
    ],
)
def test_compare_reports_rejects_mismatched_experiment_identity(field: str, value: Any) -> None:
    baseline, candidate = eligible_pair()
    candidate[field] = value

    with pytest.raises(ReportComparisonError, match=f"reports differ in {field}"):
        compare_reports(baseline, candidate)


def test_compare_reports_marks_fake_or_uncalibrated_runs_as_evidence_pending() -> None:
    baseline, candidate = eligible_pair()
    baseline["live"] = False
    candidate["live"] = False

    comparison = compare_reports(baseline, candidate)

    assert comparison["status"] == "evidence_pending"
    assert comparison["reasons"] == [
        {"code": "benchmark_runs_not_live"},
        {"code": "calibration_missing"},
    ]
    assert comparison["evidence_ready"] is False


def test_compare_reports_rejects_incomplete_runs() -> None:
    baseline, candidate = eligible_pair()
    candidate["status"] = "completed_with_errors"

    result = compare_reports(baseline, candidate)

    assert result["status"] == "baseline_retained"
    assert "benchmark_incomplete" in [reason["code"] for reason in result["reasons"]]
    result["provenance"] = {
        "code": {"code_commit": "a" * 40, "working_tree_dirty": False},
        "baseline_report": {"name": "baseline.json", "sha256": "b" * 64},
        "candidate_report": {"name": "candidate.json", "sha256": "c" * 64},
        "calibration_report": None,
    }
    schema_path = (
        Path(__file__).resolve().parents[2] / "evaluation" / "harness" / "report.schema.json"
    )
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    assert validator.is_valid(result)


def test_compare_reports_rejects_missing_rates() -> None:
    baseline, candidate = eligible_pair()
    del candidate["metrics"]["with_skill"]["pass_rate"]

    with pytest.raises(ReportComparisonError, match="missing metrics.with_skill.pass_rate"):
        compare_reports(baseline, candidate)


def test_compare_reports_requires_all_eight_prompts() -> None:
    baseline, candidate = eligible_pair()
    baseline["prompt_ids"] = PROMPT_IDS[:-1]
    candidate["prompt_ids"] = PROMPT_IDS[:-1]
    baseline["metrics"]["n"] = candidate["metrics"]["n"] = 7
    baseline["metrics"]["completed"] = candidate["metrics"]["completed"] = 7
    baseline["metrics"]["critical_items_by_prompt"].pop(PROMPT_IDS[-1])
    candidate["metrics"]["critical_items_by_prompt"].pop(PROMPT_IDS[-1])

    with pytest.raises(ReportComparisonError, match="same 8 completed prompts"):
        compare_reports(baseline, candidate)


def test_compare_reports_rejects_nonzero_prompt_limit() -> None:
    baseline, candidate = eligible_pair()
    baseline["prompt_limit"] = candidate["prompt_limit"] = 1

    with pytest.raises(ReportComparisonError, match="--limit 0"):
        compare_reports(baseline, candidate)


def test_compare_reports_rejects_incomplete_critical_item_detail() -> None:
    baseline, candidate = eligible_pair()
    del candidate["metrics"]["critical_items_by_prompt"][PROMPT_IDS[0]]["with_skill"][CRITICAL_ID]

    with pytest.raises(ReportComparisonError, match="critical rubric ids differ"):
        compare_reports(baseline, candidate)


def test_compare_reports_does_not_accept_mismatched_calibration() -> None:
    baseline, candidate = eligible_pair()
    calibration = calibration_report()
    calibration["judge_model"] = "other-judge"

    comparison = compare_reports(baseline, candidate, calibration=calibration)

    assert comparison["status"] == "evidence_pending"
    assert {"code": "calibration_identity_mismatch", "field": "judge_model"} in comparison[
        "reasons"
    ]


def test_compare_reports_requires_matching_calibration_prompt_version() -> None:
    baseline, candidate = eligible_pair()
    calibration = calibration_report()
    calibration["judge_prompt_version"] = 2

    comparison = compare_reports(baseline, candidate, calibration=calibration)

    assert comparison["status"] == "evidence_pending"
    assert {
        "code": "calibration_identity_mismatch",
        "field": "judge_prompt_version",
    } in comparison["reasons"]


@pytest.mark.parametrize(
    ("with_rate", "without_rate", "critical", "reason"),
    [
        (0.49, 0.30, 8, "overall_pass_rate_below_threshold"),
        (0.70, 0.61, 8, "skill_uplift_below_threshold"),
        (0.80, 0.50, 7, "critical_item_below_100_percent"),
    ],
)
def test_ai18_threshold_failures_retain_baseline(
    with_rate: float, without_rate: float, critical: int, reason: str
) -> None:
    baseline = report(instructions_hash="b" * 64)
    candidate = report(
        instructions_hash="c" * 64,
        with_skill_rate=with_rate,
        without_skill_rate=without_rate,
        critical_passed=critical,
    )
    result = compare_reports(baseline, candidate, calibration=calibration_report())
    assert result["status"] == "baseline_retained"
    assert reason in [entry["code"] for entry in result["reasons"]]


def test_exact_ai18_boundaries_pass() -> None:
    baseline = report(
        instructions_hash="b" * 64,
        with_skill_rate=0.40,
        without_skill_rate=0.40,
    )
    candidate = report(
        instructions_hash="c" * 64,
        with_skill_rate=0.50,
        without_skill_rate=0.40,
        critical_passed=8,
    )
    result = compare_reports(baseline, candidate, calibration=calibration_report())
    assert result["criteria"]["candidate_with_skill_pass_rate"] == 0.50
    assert result["criteria"]["candidate_skill_uplift"] == pytest.approx(0.10)
    assert result["status"] == "candidate_eligible"


def test_50_percent_boundary_uses_float_tolerance() -> None:
    candidate = report(
        instructions_hash="c" * 64,
        with_skill_rate=0.5 - 5e-13,
        without_skill_rate=0.4,
        critical_passed=8,
    )

    result = publish_gate(candidate, calibration=calibration_report())

    assert result["status"] == "candidate_eligible"


def test_calibration_is_reusable_across_skill_and_dataset_when_judge_pair_matches() -> None:
    baseline, candidate = eligible_pair()
    calibration = calibration_report()
    calibration.update(dataset="other-dataset", dataset_version="9", skill="other-skill")
    result = compare_reports(baseline, candidate, calibration=calibration)
    assert result["status"] == "candidate_eligible"


@pytest.mark.parametrize(
    ("target", "reason"),
    [
        ("metrics", "benchmark_errors"),
        ("usage", "llm_call_errors"),
        ("missing_metrics", "benchmark_errors"),
        ("missing_usage", "llm_call_errors"),
    ],
)
def test_benchmark_errors_return_stable_reasons(target: str, reason: str) -> None:
    baseline, candidate = eligible_pair()
    if target == "metrics":
        candidate["metrics"]["errors"] = {"provider_unavailable": 1}
    elif target == "usage":
        candidate["usage"]["errors"] = 1
    elif target == "missing_metrics":
        del candidate["metrics"]["errors"]
    else:
        del candidate["usage"]["errors"]

    result = compare_reports(baseline, candidate, calibration=calibration_report())

    assert result["status"] == "baseline_retained"
    assert reason in [entry["code"] for entry in result["reasons"]]


@pytest.mark.parametrize(
    ("target", "reason"),
    [("metrics", "benchmark_errors"), ("usage", "llm_call_errors")],
)
def test_publish_gate_returns_stable_error_reasons(target: str, reason: str) -> None:
    candidate = report(instructions_hash="c" * 64, critical_passed=8)
    if target == "metrics":
        candidate["metrics"]["errors"] = {"provider_unavailable": 1}
    else:
        candidate["usage"]["errors"] = 1

    result = publish_gate(candidate, calibration=calibration_report())

    assert result["status"] == "publish_blocked"
    assert reason in [entry["code"] for entry in result["reasons"]]


@pytest.mark.parametrize(
    ("with_rate", "without_rate", "critical", "reason"),
    [
        (0.49, 0.30, 8, "overall_pass_rate_below_threshold"),
        (0.70, 0.61, 8, "skill_uplift_below_threshold"),
        (0.80, 0.50, 7, "critical_item_below_100_percent"),
    ],
)
def test_publish_gate_threshold_failures_block_publication(
    with_rate: float, without_rate: float, critical: int, reason: str
) -> None:
    candidate = report(
        instructions_hash="c" * 64,
        with_skill_rate=with_rate,
        without_skill_rate=without_rate,
        critical_passed=critical,
    )

    result = publish_gate(candidate, calibration=calibration_report())

    # First publication has no baseline to keep: a failed criterion blocks publishing.
    assert result["status"] == "publish_blocked"
    assert result["criteria"]["passed"] is False
    assert reason in [entry["code"] for entry in result["reasons"]]


def test_publish_gate_schema_accepts_only_publish_gate_statuses() -> None:
    candidate = report(instructions_hash="c" * 64, critical_passed=7)
    result = publish_gate(candidate, calibration=calibration_report())
    result["provenance"] = {
        "code": {"code_commit": "a" * 40, "working_tree_dirty": False},
        "report": {"name": "candidate.json", "sha256": "b" * 64},
        "calibration_report": {"name": "calibration.json", "sha256": "c" * 64},
    }
    schema_path = (
        Path(__file__).resolve().parents[2] / "evaluation" / "harness" / "report.schema.json"
    )
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)

    assert result["status"] == "publish_blocked"
    assert validator.is_valid(result)
    result["status"] = "baseline_retained"
    assert not validator.is_valid(result)

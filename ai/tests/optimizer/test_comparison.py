"""Offline report comparison tests for AI-23."""

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from evaluation.harness.comparison import (
    RATE_TOLERANCE,
    ReportComparisonError,
    compare_reports,
    load_prompt_results,
    publish_gate,
)

PROMPT_IDS = [f"ai-engineer/test-{index}" for index in range(1, 9)]
CRITICAL_ID = "ai-engineer/critical"
# 1 critical + 24 other rubric items x 8 prompts = 200 decisions per arm: rates in 1/200 steps.
OTHER_IDS = [f"ai-engineer/r-{index}" for index in range(1, 25)]
RUBRIC_IDS = [CRITICAL_ID, *OTHER_IDS]


def rubric_results(
    with_rate: float, without_rate: float, critical_passed: int
) -> dict[str, dict[str, dict[str, bool]]]:
    """Every rubric decision per prompt and arm, with these pass rates: the critical item
    passes on the first `critical_passed` prompts with the skill (4 without), the other items
    fill the rest of each rate in prompt order."""
    results: dict[str, dict[str, dict[str, bool]]] = {
        prompt_id: {"with_skill": {}, "without_skill": {}} for prompt_id in PROMPT_IDS
    }
    for arm, rate, critical in (
        ("with_skill", with_rate, critical_passed),
        ("without_skill", without_rate, 4),
    ):
        others = round(rate * 8 * len(RUBRIC_IDS)) - critical
        assert 0 <= others <= 8 * len(OTHER_IDS)
        slot = 0
        for index, prompt_id in enumerate(PROMPT_IDS):
            results[prompt_id][arm][CRITICAL_ID] = index < critical
            for rubric_id in OTHER_IDS:
                results[prompt_id][arm][rubric_id] = slot < others
                slot += 1
    return results


def critical_of(
    results: dict[str, dict[str, dict[str, bool]]], critical_ids: list[str]
) -> dict[str, dict[str, dict[str, bool]]]:
    return {
        prompt_id: {
            arm: {rubric_id: scores[rubric_id] for rubric_id in critical_ids}
            for arm, scores in arms.items()
        }
        for prompt_id, arms in results.items()
    }


def redeclare(report_data: dict[str, Any], critical_ids: list[str]) -> None:
    """Declare the rates the report's own per-prompt results give (as run_benchmark does)."""
    results = report_data["metrics"]["rubric_items_by_prompt"]
    report_data["metrics"]["critical_items_by_prompt"] = critical_of(results, critical_ids)
    for arm in ("with_skill", "without_skill"):
        scores = [results[prompt_id][arm] for prompt_id in PROMPT_IDS]
        report_data["metrics"][arm] = {
            "pass_rate": sum(sum(arm_scores.values()) for arm_scores in scores)
            / sum(len(arm_scores) for arm_scores in scores),
            "critical_pass_rate": sum(arm_scores[c] for arm_scores in scores for c in critical_ids)
            / (len(scores) * len(critical_ids)),
        }


def report(
    *,
    instructions_hash: str,
    live: bool = True,
    with_skill_rate: float = 0.75,
    without_skill_rate: float = 0.5,
    critical_passed: int = 6,
) -> dict[str, Any]:
    results = rubric_results(with_skill_rate, without_skill_rate, critical_passed)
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
            "critical_items_by_prompt": critical_of(results, [CRITICAL_ID]),
            "rubric_items_by_prompt": results,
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
        "labels_provenance": {
            "kind": "human",
            "decisions": {"human": 112, "model": 0, "human_adjudicated": 0},
            "answers_sha256": "d" * 64,
        },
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
        "results": None,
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
        "baseline_results": None,
        "candidate_results": None,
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
    second_id = OTHER_IDS[-1]  # a second critical item
    for data, with_passed in ((baseline, 4), (candidate, 3)):
        results = data["metrics"]["rubric_items_by_prompt"]
        for index, prompt_id in enumerate(PROMPT_IDS):
            results[prompt_id]["with_skill"][second_id] = index < with_passed
            results[prompt_id]["without_skill"][second_id] = index < 4
        redeclare(data, [CRITICAL_ID, second_id])
    assert baseline["metrics"]["with_skill"]["critical_pass_rate"] == 10 / 16
    assert candidate["metrics"]["with_skill"]["critical_pass_rate"] == 9 / 16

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
        "baseline_results": None,
        "candidate_results": None,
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
        "results": None,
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


# ------------------------------------------------------------------ AI-159: recomputed rates


@pytest.mark.parametrize(
    ("arm", "metric", "value"),
    [
        ("with_skill", "pass_rate", 0.875 + 1 / 200),  # one rubric decision more than the results
        ("without_skill", "pass_rate", 0.5 - 1e-6),
        ("with_skill", "critical_pass_rate", 7 / 8),
    ],
)
def test_publish_gate_refuses_declared_rates_the_results_do_not_give(
    arm: str, metric: str, value: float
) -> None:
    candidate = eligible_pair()[1]
    candidate["metrics"][arm][metric] = value

    result = publish_gate(candidate, calibration=calibration_report())

    assert result["status"] == "publish_blocked"
    assert result["criteria"]["candidate_with_skill_pass_rate"] is None
    (incomplete,) = [r for r in result["reasons"] if r["code"] == "benchmark_incomplete"]
    assert f"metrics.{arm}.{metric}" in incomplete["detail"]
    assert "does not match the per-prompt results" in incomplete["detail"]


@pytest.mark.parametrize("which", ["baseline", "candidate"])
@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        (("with_skill", "pass_rate"), 0.9, "metrics.with_skill.pass_rate"),
        (("without_skill", "critical_pass_rate"), 0.625, "without_skill.critical_pass_rate"),
        (("with_skill", "passed"), 1, "metrics.with_skill.passed"),
        (("uplift",), 0.5, "metrics.uplift"),
    ],
)
def test_compare_refuses_declared_rates_or_counts_the_results_do_not_give(
    which: str, field: tuple[str, ...], value: Any, match: str
) -> None:
    baseline, candidate = eligible_pair()
    target = baseline if which == "baseline" else candidate
    if len(field) == 2:
        target["metrics"][field[0]][field[1]] = value
    else:
        target["metrics"][field[0]] = value

    with pytest.raises(ReportComparisonError, match=match):
        compare_reports(baseline, candidate, calibration=calibration_report())


def test_a_declared_rate_within_the_tolerance_is_accepted_and_the_recomputed_one_used() -> None:
    baseline, candidate = eligible_pair()
    candidate["metrics"]["with_skill"]["pass_rate"] = 0.875 + RATE_TOLERANCE / 2

    comparison = compare_reports(baseline, candidate, calibration=calibration_report())

    assert comparison["status"] == "candidate_eligible"
    assert comparison["criteria"]["candidate_with_skill_pass_rate"] == 175 / 200
    assert comparison["rates"]["with_skill_pass_rate"]["candidate"] == 175 / 200


def test_the_gates_use_the_results_not_the_declared_rates() -> None:
    # The results are the truth: they pass fewer items than an earlier declaration claimed,
    # and the report's declaration matches them, so the gate measures them.
    candidate = report(instructions_hash="c" * 64, with_skill_rate=0.49, critical_passed=8)
    result = publish_gate(candidate, calibration=calibration_report())
    assert result["criteria"]["candidate_with_skill_pass_rate"] == 98 / 200
    assert "overall_pass_rate_below_threshold" in [r["code"] for r in result["reasons"]]
    # declaring a passing rate over the same results is refused, not believed
    candidate["metrics"]["with_skill"]["pass_rate"] = 0.875
    assert publish_gate(candidate, calibration=calibration_report())["status"] == "publish_blocked"


def test_a_report_without_per_prompt_results_is_refused() -> None:
    baseline, candidate = eligible_pair()
    del candidate["metrics"]["rubric_items_by_prompt"]

    gate = publish_gate(candidate, calibration=calibration_report())
    assert gate["status"] == "publish_blocked"
    assert "no per-prompt rubric results" in gate["reasons"][0]["detail"]
    with pytest.raises(ReportComparisonError, match="no per-prompt rubric results"):
        compare_reports(baseline, candidate, calibration=calibration_report())


def test_supplied_results_stand_in_for_a_report_made_before_the_field() -> None:
    baseline, candidate = eligible_pair()
    baseline_results = baseline["metrics"].pop("rubric_items_by_prompt")
    candidate_results = candidate["metrics"].pop("rubric_items_by_prompt")

    comparison = compare_reports(
        baseline,
        candidate,
        calibration=calibration_report(),
        baseline_results=baseline_results,
        candidate_results=candidate_results,
    )
    gate = publish_gate(candidate, calibration=calibration_report(), results=candidate_results)

    assert comparison["status"] == gate["status"] == "candidate_eligible"
    other = json.loads(json.dumps(candidate_results))
    other[PROMPT_IDS[0]]["with_skill"][OTHER_IDS[-1]] ^= True
    with pytest.raises(ReportComparisonError, match="does not match the per-prompt results"):
        compare_reports(
            baseline, candidate, baseline_results=baseline_results, candidate_results=other
        )


def test_supplied_results_must_agree_with_the_reports_own() -> None:
    baseline, candidate = eligible_pair()
    other = json.loads(json.dumps(candidate["metrics"]["rubric_items_by_prompt"]))
    other[PROMPT_IDS[0]]["with_skill"][OTHER_IDS[-1]] ^= True

    with pytest.raises(ReportComparisonError, match="results file differs"):
        compare_reports(baseline, candidate, candidate_results=other)


@pytest.mark.parametrize("problem", ["critical disagrees", "prompt missing", "rubric ids differ"])
def test_per_prompt_results_that_cannot_be_are_refused(problem: str) -> None:
    baseline, candidate = eligible_pair()
    results = candidate["metrics"]["rubric_items_by_prompt"]
    if problem == "critical disagrees":
        candidate["metrics"]["critical_items_by_prompt"][PROMPT_IDS[0]]["without_skill"][
            CRITICAL_ID
        ] ^= True
        match = "disagrees with the per-prompt results"
    elif problem == "prompt missing":
        del results[PROMPT_IDS[-1]]
        match = "cover exactly the report's prompt ids"
    else:
        del results[PROMPT_IDS[-1]]["without_skill"][OTHER_IDS[0]]
        match = "rubric ids differ"

    with pytest.raises(ReportComparisonError, match=match):
        compare_reports(baseline, candidate, calibration=calibration_report())


def test_load_prompt_results_reads_both_prediction_forms_and_no_answer() -> None:
    raw = {
        "record_type": "prediction",
        "status": "completed",
        "prompt_id": "s/tp-1",
        "arms": {
            arm: {
                "answer": "ANSWER TEXT",
                "scores": [
                    {"rubric_id": "s/r-1", "passed": True, "rationale": "WHY"},
                    {"rubric_id": "s/r-2", "passed": arm == "with_skill", "rationale": "WHY"},
                ],
            }
            for arm in ("with_skill", "without_skill")
        },
    }
    failed = {"record_type": "prediction", "status": "failed", "prompt_id": "s/tp-3"}
    predicted: dict[str, list[str]] = {
        "with_skill_passed": ["s/r-1"],
        "with_skill_failed": ["s/r-2"],
        "without_skill_passed": [],
        "without_skill_failed": ["s/r-1", "s/r-2"],
    }
    tracked = {"id": "harness_s:s/tp-2", "error": None, "expected": {}, "predicted": predicted}
    tracked_failed = {
        "id": "harness_s:s/tp-4",
        "error": "provider_unavailable",
        "expected": {},
        "predicted": dict.fromkeys(predicted),
    }

    results = load_prompt_results(
        [json.dumps(row) for row in (raw, failed, tracked, tracked_failed)] + [""]
    )

    assert results == {
        "s/tp-1": {
            "with_skill": {"s/r-1": True, "s/r-2": True},
            "without_skill": {"s/r-1": True, "s/r-2": False},
        },
        "s/tp-2": {
            "with_skill": {"s/r-1": True, "s/r-2": False},
            "without_skill": {"s/r-1": False, "s/r-2": False},
        },
    }
    assert "ANSWER" not in json.dumps(results) and "WHY" not in json.dumps(results)
    with pytest.raises(ReportComparisonError, match="repeat prompt"):
        load_prompt_results([json.dumps(raw), json.dumps(raw)])
    with pytest.raises(ReportComparisonError, match="not a benchmark prediction"):
        load_prompt_results([json.dumps({"record_type": "calibration_decision"})])


# ------------------------------------------------------------------ AI-159: human labels only


@pytest.mark.parametrize(
    "problem",
    ["hybrid status", "hybrid kind under passed", "adjudicated count", "no provenance"],
)
def test_a_calibration_on_labels_that_are_not_all_human_is_never_evidence(problem: str) -> None:
    baseline, candidate = eligible_pair()
    calibration = calibration_report()
    if problem == "hybrid status":
        calibration["status"] = "hybrid_labels"
        calibration["result"]["passed"] = False
        calibration["labels_provenance"]["kind"] = "hybrid"
    elif problem == "hybrid kind under passed":  # an edited report: status alone is not enough
        calibration["labels_provenance"]["kind"] = "hybrid"
    elif problem == "adjudicated count":
        calibration["labels_provenance"]["decisions"]["human_adjudicated"] = 23
    else:
        del calibration["labels_provenance"]

    comparison = compare_reports(baseline, candidate, calibration=calibration)
    gate = publish_gate(candidate, calibration=calibration)

    for result in (comparison, gate):
        assert result["status"] == "evidence_pending"
        assert {"code": "calibration_not_passed"} in result["reasons"]
        assert result["evidence_ready"] is False


def test_the_e22_comparison_artifact_is_what_compare_gives_on_its_tracked_inputs() -> None:
    """AI-23's recorded decision (registry data_files): the current code, on the two E22
    reports, their tracked runs and E21's calibration report, gives exactly the artifact
    (except provenance), and the artifact is valid against the current schema."""
    reports = Path(__file__).resolve().parents[2] / "evaluation" / "harness" / "reports"

    def read(name: str) -> dict[str, Any]:
        data: dict[str, Any] = json.loads((reports / name).read_text(encoding="utf-8"))
        return data

    def results(run: str) -> dict[str, Any]:
        lines = (reports / "runs" / run / "predictions.jsonl").read_text(encoding="utf-8")
        return load_prompt_results(lines.splitlines())

    artifact = read("optimizer-comparison-review-nda-2026-12-19.json")
    got = compare_reports(
        read("harness-review-nda-ai23-baseline-2026-12-19.json"),
        read("harness-review-nda-ai23-candidate-2026-12-19.json"),
        calibration=read("calibration-review-nda-2026-12-19.json"),
        baseline_results=results("20261219T134628Z-ai23-baseline"),
        candidate_results=results("20261219T134839Z-ai23-candidate"),
    )

    assert got == {key: value for key, value in artifact.items() if key != "provenance"}
    assert got["status"] == "candidate_eligible" and got["reasons"] == []
    schema_path = reports.parent / "report.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(
        artifact
    )

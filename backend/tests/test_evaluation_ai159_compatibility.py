import pytest
from pydantic import ValidationError

from backend.app.schemas.evaluation_results import (
    BenchmarkMetrics,
    CalibrationResult,
    OptimizationComparison,
)


def make_metrics():
    arm = {
        "rubric_items": 1,
        "passed": 1,
        "pass_rate": 1.0,
        "critical_items": 1,
        "critical_passed": 1,
        "critical_pass_rate": 1.0,
    }

    return {
        "n": 1,
        "completed": 1,
        "with_skill": arm.copy(),
        "without_skill": arm.copy(),
        "uplift": 0.0,
        "errors": {},
    }


def test_legacy_metrics_without_rubric_items():
    metrics = BenchmarkMetrics.model_validate(make_metrics())

    assert metrics.rubric_items_by_prompt is None


def test_new_metrics_with_rubric_items():
    payload = make_metrics()

    payload["rubric_items_by_prompt"] = {
        "prompt-1": {
            "with_skill": {"rubric-1": True},
            "without_skill": {"rubric-1": True},
        }
    }

    metrics = BenchmarkMetrics.model_validate(payload)

    assert (
        metrics.rubric_items_by_prompt
        == payload["rubric_items_by_prompt"]
    )


def test_rubric_items_json_roundtrip():
    payload = make_metrics()

    payload["rubric_items_by_prompt"] = {
        "prompt-1": {
            "with_skill": {"rubric-1": True},
            "without_skill": {"rubric-1": False},
        }
    }

    original = BenchmarkMetrics.model_validate(payload)

    restored = BenchmarkMetrics.model_validate_json(
        original.model_dump_json()
    )

    assert restored == original


def test_invalid_rubric_items_rejected():
    payload = make_metrics()
    payload["rubric_items_by_prompt"] = "invalid"

    with pytest.raises(ValidationError):
        BenchmarkMetrics.model_validate(payload)


def test_unknown_metrics_field_rejected():
    payload = make_metrics()
    payload["unknown_field"] = True

    with pytest.raises(ValidationError):
        BenchmarkMetrics.model_validate(payload)


def test_hybrid_calibration_status():
    calibration = CalibrationResult.model_validate(
        {
            "n": 16,
            "matches": 16,
            "agreement": 1.0,
            "threshold": 0.8,
            "passed": False,
            "reason": "Labels are not all human",
            "cohen_kappa": None,
            "status": "hybrid_labels",
            "labels": 16,
            "minimum_labels": 16,
        }
    )

    assert calibration.status == "hybrid_labels"
    assert calibration.passed is False


@pytest.mark.parametrize(
    "calibration_status",
    [
        "missing",
        "not_calibrated",
        "passed",
        "failed",
        "hybrid_labels",
    ],
)
def test_comparison_calibration_status(calibration_status):
    comparison = OptimizationComparison.model_validate(
        {
            "report_type": "optimizer_comparison",
            "status": "baseline_retained",
            "reasons": [
                {"code": "calibration_not_passed"}
            ],
            "evidence_ready": False,
            "dataset": "test-dataset",
            "dataset_version": "1.0",
            "dataset_sha256": "a" * 64,
            "skill": "test-skill",
            "prompt_count": 1,
            "prompt_versions": {},
            "models": {},
            "baseline_instructions_sha256": "b" * 64,
            "candidate_instructions_sha256": "c" * 64,
            "judge_calibration": calibration_status,
            "rates": {},
            "interpretation": "Baseline retained",
        }
    )

    assert comparison.judge_calibration == calibration_status
    assert comparison.status == "baseline_retained"
    assert comparison.evidence_ready is False
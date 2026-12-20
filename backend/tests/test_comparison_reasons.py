import pytest
from pydantic import TypeAdapter, ValidationError

from backend.app.schemas.evaluation_results import ComparisonReason


adapter = TypeAdapter(ComparisonReason)


@pytest.mark.parametrize(
    "payload",
    [
        {"code": "benchmark_runs_not_live"},
        {"code": "skill_not_reviewed"},
        {"code": "calibration_missing"},
        {"code": "calibration_not_passed"},
        {"code": "calibration_result_missing"},
        {"code": "calibration_result_not_passed"},
        {"code": "calibration_calls_failed"},
        {"code": "calibration_not_live"},
        {
            "code": "skill_effect_below_threshold",
            "observed": 0.0,
            "required": 0.04,
        },
        {
            "code": "critical_item_regressed",
            "rubric_id": "ai-engineer/r-4",
            "baseline_passed_prompts": 8,
            "candidate_passed_prompts": 7,
        },
        {
            "code": "calibration_labels_insufficient",
            "labels": 8,
            "minimum_labels": 16,
        },
        {
            "code": "calibration_labels_insufficient",
            "labels": None,
            "minimum_labels": 16,
        },
        {
            "code": "calibration_labels_insufficient",
            "labels": "invalid",
            "minimum_labels": 16,
        },
        {
            "code": "calibration_labels_insufficient",
            "labels": True,
            "minimum_labels": 16,
        },
    ],
)
def test_comparison_reason_round_trip(payload):
    result = adapter.validate_python(payload)
    assert result.model_dump(mode="json") == payload


@pytest.mark.parametrize(
    "field",
    [
        "dataset",
        "dataset_version",
        "dataset_sha256",
        "skill",
        "judge_model",
        "judge_prompt_version",
    ],
)
def test_calibration_identity_reason(field):
    payload = {
        "code": "calibration_identity_mismatch",
        "field": field,
    }
    result = adapter.validate_python(payload)
    assert result.model_dump(mode="json") == payload


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"code": "unknown_reason"},
        {"code": "skill_effect_below_threshold"},
        {"code": "critical_item_regressed"},
        {"code": "calibration_identity_mismatch"},
        {
            "code": "calibration_identity_mismatch",
            "field": "unknown",
        },
        {
            "code": "calibration_missing",
            "unexpected": True,
        },
        {
            "code": "calibration_labels_insufficient",
            "minimum_labels": 16,
        },
    ],
)
def test_invalid_comparison_reason(payload):
    with pytest.raises(ValidationError):
        adapter.validate_python(payload)


def test_comparison_reason_schema_has_discriminator():
    schema = adapter.json_schema()
    assert schema["discriminator"]["propertyName"] == "code"
    assert set(schema["discriminator"]["mapping"]) == {
        "benchmark_runs_not_live",
        "skill_not_reviewed",
        "calibration_missing",
        "calibration_not_passed",
        "calibration_result_missing",
        "calibration_result_not_passed",
        "calibration_calls_failed",
        "calibration_not_live",
        "skill_effect_below_threshold",
        "critical_item_regressed",
        "calibration_labels_insufficient",
        "calibration_identity_mismatch",
        "overall_pass_rate_below_threshold",
        "skill_uplift_below_threshold",
        "critical_item_below_100_percent",
        "benchmark_errors",
        "llm_call_errors",
        "benchmark_incomplete",
    }
    assert {item["$ref"] for item in schema["oneOf"]} == set(
        schema["discriminator"]["mapping"].values()
    )

@pytest.mark.parametrize(
    "payload",
    [
        {"code": "overall_pass_rate_below_threshold",
         "observed": 0.3, "required": 0.5},
        {"code": "skill_uplift_below_threshold",
         "observed": -0.2, "required": 0.1},
        {"code": "critical_item_below_100_percent",
         "rubric_id": "r-1", "candidate_passed_prompts": 7,
         "required_prompts": 8},
        {"code": "benchmark_errors",
         "run": "baseline", "errors": {"timeout": 1}},
        {"code": "llm_call_errors",
         "run": "candidate", "errors": 1},
        {"code": "benchmark_incomplete",
         "detail": "Missing prompts"},
        {"code": "benchmark_incomplete",
         "run": "candidate", "status": "failed"},
    ],
)
def test_ai18_comparison_reasons(payload):
    result = adapter.validate_python(payload)
    assert result.code == payload["code"]


@pytest.mark.parametrize(
    "payload",
    [
        {"code": "benchmark_incomplete"},
        {"code": "benchmark_incomplete", "run": "candidate"},
        {"code": "benchmark_incomplete", "detail": None},
        {"code": "benchmark_incomplete", "status": "failed"},
        {"code": "benchmark_incomplete", "detail": "error",
         "run": "candidate", "status": "failed"},
        {"code": "skill_uplift_below_threshold",
         "observed": -2, "required": 0.1},
    ],
)
def test_invalid_ai18_comparison_reasons(payload):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        adapter.validate_python(payload)

@pytest.mark.parametrize(
    "payload",
    [
        {"code": "benchmark_incomplete", "detail": "Missing prompts"},
        {"code": "benchmark_incomplete", "run": "candidate", "status": "failed"},
        {"code": "benchmark_incomplete", "run": "baseline", "status": None},
    ],
)
def test_incomplete_reason_roundtrip(payload):
    result = adapter.validate_python(payload)
    serialized = adapter.dump_python(result, mode="json")
    assert serialized == payload
    adapter.validate_python(serialized)

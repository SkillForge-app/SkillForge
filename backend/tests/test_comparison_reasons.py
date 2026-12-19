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
    assert len(schema["discriminator"]["mapping"]) == 12
    assert len(schema["oneOf"]) == 5

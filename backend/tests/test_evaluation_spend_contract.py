import pytest
from pydantic import ValidationError

from backend.app.schemas.evaluation_results import (
    EvaluationReport,
    EvaluationSpend,
)


def test_fake_spend_contract():
    data = {
        "max_cost_usd": None,
        "spent_usd": 0.0,
        "stopped_at_cap": False,
        "stop_reason": None,
    }
    assert EvaluationSpend.model_validate(data).model_dump() == data


def test_stopped_spend_contract():
    data = {
        "max_cost_usd": 1.0,
        "spent_usd": 1.02,
        "stopped_at_cap": True,
        "stop_reason": "budget exceeded",
    }
    assert EvaluationSpend.model_validate(data).model_dump() == data


@pytest.mark.parametrize(
    "changes",
    [
        {"spent_usd": -1.0},
        {"max_cost_usd": -1.0},
        {"max_cost_usd": 0.0},
        {"unexpected_field": True},
    ],
)
def test_invalid_spend_contract(changes):
    data = {
        "max_cost_usd": None,
        "spent_usd": 0.0,
        "stopped_at_cap": False,
        "stop_reason": None,
    }
    data.update(changes)
    with pytest.raises(ValidationError):
        EvaluationSpend.model_validate(data)


def test_legacy_report_fields_remain_optional():
    fields = EvaluationReport.model_fields
    assert not fields["spend"].is_required()
    assert not fields["models_answered"].is_required()


def test_report_schema_exposes_new_fields():
    schema = EvaluationReport.model_json_schema()
    assert "spend" in schema["properties"]
    assert "models_answered" in schema["properties"]

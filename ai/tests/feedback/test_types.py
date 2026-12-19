"""Contract A5 input and output models, settings and schema (AI-24). No network."""

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from core.feedback import (
    AREAS,
    FEEDBACK_CATEGORIES,
    SETTINGS_PATH,
    FeedbackInputError,
    PrioritiesFile,
    RatingEvent,
    load_events,
    load_settings,
    spec_field_exists,
)
from core.feedback.types import SCHEMA_PATH, render_schema
from core.llm.errors import ConfigError
from tests.feedback.helpers import EXAMPLE, event_json


def props(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {"request_id": "a0000000-0000-4000-8000-000000000001", "rating": 3}
    data.update(changes)
    return data


def test_a_valid_event_loads() -> None:
    data = event_json(properties=props(feedback_categories=["steps_unclear"]))
    event = RatingEvent.model_validate(data)
    assert event.properties.feedback_categories == ["steps_unclear"]
    assert event.occurred_at.utcoffset() is not None


@pytest.mark.parametrize("rating", [0, 6, 3.0, "3", True])
def test_a_rating_must_be_a_whole_number_from_1_to_5(rating: object) -> None:
    with pytest.raises(ValidationError):
        RatingEvent.model_validate(event_json(properties=props(rating=rating)))


def test_unknown_and_repeated_categories_are_rejected() -> None:
    with pytest.raises(ValidationError):
        RatingEvent.model_validate(event_json(properties=props(feedback_categories=["too_slow"])))
    twice = props(feedback_categories=["steps_unclear", "steps_unclear"])
    with pytest.raises(ValidationError, match="listed twice"):
        RatingEvent.model_validate(event_json(properties=twice))


@pytest.mark.parametrize("name", ["comment", "text", "url", "email", "prompt"])
def test_properties_that_may_carry_personal_data_are_rejected(name: str) -> None:
    with pytest.raises(ValidationError, match="personal data or text"):
        RatingEvent.model_validate(event_json(properties=props(**{name: "x"})))


def test_any_other_extra_property_is_rejected() -> None:
    with pytest.raises(ValidationError, match="Extra inputs"):
        RatingEvent.model_validate(event_json(properties=props(has_comment=True)))


@pytest.mark.parametrize(
    "changes",
    [
        {"event_name": "skill_request_started"},
        {"schema_version": 2},
        {"platform": "chatgpt"},
        {"occurred_at": "2026-11-20T10:00:00"},  # no time zone
        {"actor_key": ""},
    ],
)
def test_the_envelope_follows_de12(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        RatingEvent.model_validate(event_json(**changes))


def test_load_errors_name_the_line_but_never_the_value(tmp_path: Path) -> None:
    path = tmp_path / "ratings.jsonl"
    good = json.dumps(event_json())
    bad = json.dumps(event_json(properties=props(rating="sensitive-value-xyz")))
    path.write_text(good + "\n\n" + bad + "\n", encoding="utf-8")
    with pytest.raises(FeedbackInputError) as caught:
        load_events(path)
    assert str(caught.value).startswith("ratings.jsonl:3: properties.rating")
    assert "sensitive-value-xyz" not in str(caught.value)


def test_every_area_field_is_a_skillspec_field() -> None:
    settings = load_settings()
    for area in AREAS:
        for path in settings.areas[area]:
            assert spec_field_exists(path), path


@pytest.mark.parametrize(
    "path",
    ["procedures.steps", "skill[].name", "nope", "triggers.use_when.x", "guardrails[].colour"],
)
def test_spec_field_exists_rejects_paths_that_are_not_fields(path: str) -> None:
    assert not spec_field_exists(path)


def test_every_category_points_at_a_real_area() -> None:
    settings = load_settings()
    assert set(settings.categories) == set(FEEDBACK_CATEGORIES)
    pointed = {c.area for c in settings.categories.values()}
    assert pointed == set(AREAS) - {"unspecified"}


def test_an_incomplete_settings_file_is_a_config_error(tmp_path: Path) -> None:
    text = SETTINGS_PATH.read_text(encoding="utf-8").replace("  too_narrow:", "  # too_narrow:")
    path = tmp_path / "priorities.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match="is invalid"):
        load_settings(path)


def test_a_settings_field_that_is_not_in_skillspec_is_a_config_error(tmp_path: Path) -> None:
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    path = tmp_path / "priorities.yaml"
    path.write_text(text.replace('"procedures[].steps"', '"procedures[].stepz"'), encoding="utf-8")
    with pytest.raises(ConfigError, match="is invalid"):
        load_settings(path)


def test_the_schema_file_is_current() -> None:
    assert SCHEMA_PATH.read_text(encoding="utf-8") == render_schema()


def test_the_fake_for_ai23_matches_the_schema_and_the_models() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(data)
    PrioritiesFile.model_validate(data)


def test_ranks_must_run_from_one() -> None:
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["priorities"][0]["rank"] = 2
    with pytest.raises(ValidationError, match="ranked"):
        PrioritiesFile.model_validate(data)

import pytest
from pydantic import ValidationError

from backend.app.schemas.projects import ProjectUpdate
from backend.app.schemas.repositories import RepositoryUpdate
from backend.app.schemas.design_runs import DesignRunResponse
from backend.app.main import app


@pytest.mark.parametrize(
    "model,field",
    [
        (ProjectUpdate, "name"),
        (RepositoryUpdate, "provider"),
        (RepositoryUpdate, "repository_url"),
    ],
)
def test_update_fields_reject_null(model, field):
    with pytest.raises(ValidationError):
        model(**{field: None})


@pytest.mark.parametrize(
    "model",
    [ProjectUpdate, RepositoryUpdate],
)
def test_update_fields_can_be_omitted(model):
    assert model().model_dump(exclude_unset=True) == {}


def test_project_name_update():
    assert ProjectUpdate(name="SkillForge").model_dump(
        exclude_unset=True
    ) == {"name": "SkillForge"}


def test_repository_provider_update():
    assert RepositoryUpdate(provider="github").model_dump(
        exclude_unset=True
    ) == {"provider": "github"}


def test_repository_url_update():
    payload = RepositoryUpdate(
        repository_url="https://github.com/example/project"
    )
    assert str(payload.repository_url) == (
        "https://github.com/example/project"
    )


def test_nullable_fields_remain_nullable():
    assert ProjectUpdate(description=None).model_dump(
        exclude_unset=True
    ) == {"description": None}

    assert RepositoryUpdate(default_branch=None).model_dump(
        exclude_unset=True
    ) == {"default_branch": None}


@pytest.mark.parametrize(
    "schema_name,field",
    [
        ("ProjectUpdate", "name"),
        ("RepositoryUpdate", "provider"),
        ("RepositoryUpdate", "repository_url"),
    ],
)
def test_openapi_optional_non_nullable_fields(schema_name, field):
    schema = app.openapi()["components"]["schemas"][schema_name]
    property_schema = schema["properties"][field]

    assert field not in schema.get("required", [])
    assert property_schema["type"] == "string"
    assert "anyOf" not in property_schema
    assert "default" not in property_schema


def test_design_run_status_enum():
    expected = {
        "queued",
        "running",
        "needs_input", "awaiting_decision",
        "completed",
        "blocked",
        "retry_later",
        "failed",
    }

    schema = DesignRunResponse.model_json_schema()
    assert set(schema["properties"]["status"]["enum"]) == expected

    contract = app.openapi()["components"]["schemas"]
    assert set(
        contract["DesignRunResponse"]["properties"]["status"]["enum"]
    ) == expected


@pytest.mark.parametrize(
    "field,model",
    [
        ("questions", "ClarifyingQuestion"),
        ("progress", "ProgressEvent"),
        ("issues", "IssueRecord"),
    ],
)
def test_design_run_nested_schemas(field, model):
    schemas = app.openapi()["components"]["schemas"]
    items = schemas["DesignRunResponse"]["properties"][field]["items"]
    assert items["$ref"] == f"#/components/schemas/{model}"
    assert model in schemas


@pytest.mark.parametrize(
    "model_name,payload",
    [
        (
            "ClarifyingQuestion",
            {"id": "q1", "text": "Who is the audience?", "about": "audience"},
        ),
        (
            "ProgressEvent",
            {
                "step": "design",
                "stage": "started",
                "attempt": None,
                "message": "Starting design",
            },
        ),
        (
            "IssueRecord",
            {
                "path": "skill.name",
                "code": "invalid",
                "message": "Invalid name",
                "severity": "error",
            },
        ),
    ],
)
def test_valid_design_run_payloads(model_name, payload):
    from backend.app.schemas import design_runs

    model = getattr(design_runs, model_name)
    assert model.model_validate(payload).model_dump() == payload


@pytest.mark.parametrize(
    "model_name,payload",
    [
        (
            "ClarifyingQuestion",
            {"id": "q9", "text": "Question", "about": "audience"},
        ),
        (
            "ProgressEvent",
            {"step": "design", "stage": "unknown", "message": "Invalid"},
        ),
        (
            "IssueRecord",
            {
                "path": "skill.name",
                "code": "invalid",
                "message": "Invalid",
                "severity": "unknown",
            },
        ),
    ],
)
def test_invalid_design_run_payloads(model_name, payload):
    from backend.app.schemas import design_runs

    model = getattr(design_runs, model_name)

    with pytest.raises(ValidationError):
        model.model_validate(payload)

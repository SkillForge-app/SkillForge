import json
from pathlib import Path

from backend.app.main import app


CONTRACT_PATH = (
    Path(__file__).resolve().parents[1]
    / "contracts"
    / "openapi.v1.json"
)


def test_openapi_contract_exists():
    assert CONTRACT_PATH.is_file()


def test_openapi_contract_matches_application():
    saved_contract = json.loads(
        CONTRACT_PATH.read_text(encoding="utf-8")
    )

    assert saved_contract == app.openapi(), (
        "OpenAPI contract is outdated. Regenerate the contract."
    )


def test_openapi_version():
    schema = app.openapi()

    assert schema["openapi"].startswith("3.1.")


def test_operation_ids_are_unique():
    schema = app.openapi()

    operation_ids = [
        operation["operationId"]
        for path in schema["paths"].values()
        for method, operation in path.items()
        if method in {
            "get", "post", "put", "patch",
            "delete", "head", "options", "trace"
        }
    ]

    assert len(operation_ids) == len(set(operation_ids))


def test_health_response_schema():
    schema = app.openapi()

    response = schema["paths"]["/health"]["get"]["responses"]["200"]

    assert response["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/HealthResponse"
    }


def test_download_response_contract():
    schema = app.openapi()

    responses = schema["paths"][
        "/api/v1/runs/{run_id}/download"
    ]["get"]["responses"]

    content = responses["200"]["content"]

    assert "application/zip" in content
    assert "application/json" not in content

    assert content["application/zip"]["schema"] == {
        "type": "string",
        "format": "binary",
    }

    assert "Content-Disposition" in responses["200"]["headers"]

    assert "404" in responses
    assert "409" in responses
    assert "422" in responses


def test_required_api_paths():
    paths = app.openapi()["paths"]

    required_paths = {
        "/health",
        "/api/v1/projects",
        "/api/v1/specs/validate",
        "/api/v1/runs",
        "/api/v1/runs/{run_id}/download",
        "/api/v1/design-runs",
        "/api/v1/design-runs/{run_id}/answers",
        "/api/v1/benchmark/tasks",
        "/api/v1/benchmark/runs",
        "/api/v1/benchmark/scorecards",
    }

    assert required_paths.issubset(paths)
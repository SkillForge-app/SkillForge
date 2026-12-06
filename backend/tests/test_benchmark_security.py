import pytest

from backend.app.core.benchmark_security import (
    validate_benchmark_config,
    validate_dataset_version,
)


@pytest.mark.parametrize(
    "version",
    [
        "../secret",
        "../../config",
        "/etc",
        "C:\\Windows",
        "..",
        "",
        None,
        123,
    ],
)
def test_invalid_dataset_version(version):
    with pytest.raises(ValueError):
        validate_dataset_version(version)


@pytest.mark.parametrize(
    "version",
    ["v1", "0.1.0", "1.0.0"],
)
def test_valid_dataset_version(version):
    assert validate_dataset_version(version) == version


@pytest.mark.parametrize(
    "config",
    [
        {"release_dir": "/etc"},
        {"release_dir": "../private"},
        {"release_dir": None},
        {"dataset_version": "../secret"},
        {"skill_name": "../../secret"},
        {"skill_name": 123},
        {"concurrency": 0},
        {"concurrency": -1},
        {"concurrency": 9},
        {"concurrency": 100000},
        {"concurrency": True},
        {"concurrency": "2"},
        {"concurrency": 2.5},
        {"budget_usd": -1},
        {"budget_usd": 0},
        {"budget_usd": 100000},
        {"budget_usd": True},
        {"budget_usd": "2"},
        {"budget_usd": float("inf")},
        {"budget_usd": float("nan")},
        {"budget_usd": None},
    ],
)
def test_invalid_benchmark_config(config):
    with pytest.raises(ValueError):
        validate_benchmark_config(config)


@pytest.mark.parametrize(
    "config",
    [
        {},
        {"samples": 5},
        {"concurrency": 1},
        {"concurrency": 8},
        {"budget_usd": 0.5},
        {"budget_usd": 5},
        {
            "skill_name": "ai-engineer",
            "dataset_version": "1.0.0",
            "concurrency": 2,
            "budget_usd": 1.5,
        },
    ],
)
def test_valid_benchmark_config(config):
    assert validate_benchmark_config(config) == config


@pytest.mark.parametrize(
    "config",
    [
        {"release_dir": "../private"},
        {"skill_name": "../../secret"},
        {"dataset_version": "../secret"},
        {"concurrency": 100},
        {"budget_usd": -5},
    ],
)
def test_benchmark_schemas_reject_unsafe_config(config):
    from uuid import uuid4

    from pydantic import ValidationError

    from backend.app.schemas.benchmark import (
        BenchmarkTaskCreate,
        BenchmarkRunCreate,
    )

    with pytest.raises(ValidationError):
        BenchmarkTaskCreate(
            name="security-test",
            task_type="benchmark",
            config=config,
        )

    with pytest.raises(ValidationError):
        BenchmarkRunCreate(
            task_id=uuid4(),
            spec_version_id=uuid4(),
            platform="claude_code",
            config=config,
        )


@pytest.mark.parametrize(
    "version",
    ["../secret", "/etc", "..", "C:\\Windows"],
)
def test_benchmark_task_rejects_unsafe_version(version):
    from pydantic import ValidationError

    from backend.app.schemas.benchmark import BenchmarkTaskCreate

    with pytest.raises(ValidationError):
        BenchmarkTaskCreate(
            name="security-test",
            task_type="benchmark",
            dataset_version=version,
        )

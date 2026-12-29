import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from core.spec import PLATFORM_LIMITS
from evaluation.trigger.__main__ import main as trigger_main
from evaluation.trigger.data import (
    TriggerProfile,
    TriggerRelease,
    load_profiles,
    load_release,
)
from evaluation.trigger.evaluate import build_cases


def release_path() -> Path:
    return (
        Path(__file__).resolve().parents[2]
        / "evaluation"
        / "benchmarks"
        / "seed"
        / "releases"
        / "1.0.0"
    )


def profile_data(release: TriggerRelease) -> dict[str, Any]:
    return {
        "dataset": release.dataset,
        "version": release.version,
        "dataset_sha256": release.dataset_sha256,
        "profiles": [
            {
                "skill": skill.name,
                "target": target,
                "description": f"Fixture description for {skill.name} on {target}.",
            }
            for skill in release.skills
            for target in skill.targets
        ],
    }


def write_profiles(path: Path, data: dict[str, Any]) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_loads_verified_release_and_complete_profiles(tmp_path: Path) -> None:
    release = load_release(release_path())
    profiles_file = write_profiles(tmp_path / "profiles.json", profile_data(release))
    profiles = load_profiles(profiles_file, release)

    assert len(release.skills) == 10
    assert len(release.prompts) == 140
    assert len(profiles) == sum(len(skill.targets) for skill in release.skills)
    assert len(build_cases(release, profiles)) == sum(
        len(skill.targets) * sum(prompt.skill == skill.name for prompt in release.prompts)
        for skill in release.skills
    )


def test_rejects_missing_and_duplicate_skill_target_pairs(tmp_path: Path) -> None:
    release = load_release(release_path())
    data = profile_data(release)
    missing = dict(data, profiles=data["profiles"][:-1])
    with pytest.raises(ValueError, match="cover every seed skill/target pair"):
        load_profiles(write_profiles(tmp_path / "missing.json", missing), release)

    duplicate = dict(data, profiles=[*data["profiles"], data["profiles"][0]])
    with pytest.raises(ValueError, match="duplicate skill/target pairs"):
        load_profiles(write_profiles(tmp_path / "duplicate.json", duplicate), release)


def test_rejects_stale_release_hash_and_oversized_description(tmp_path: Path) -> None:
    release = load_release(release_path())
    data = profile_data(release)
    wrong_release = dict(data, dataset_sha256="0" * 64)
    with pytest.raises(ValueError, match="do not match"):
        load_profiles(write_profiles(tmp_path / "stale.json", wrong_release), release)

    first = data["profiles"][0]
    target = first["target"]
    first["description"] = "x" * (PLATFORM_LIMITS[target].description + 1)
    with pytest.raises(ValueError, match="exceeds the"):
        load_profiles(write_profiles(tmp_path / "oversized.json", data), release)

    data = profile_data(release)
    data["profiles"][0]["description"] = " \t\n "
    with pytest.raises(ValueError, match="invalid trigger profile file"):
        load_profiles(write_profiles(tmp_path / "blank.json", data), release)


def test_profile_schema_matches_profile_model() -> None:
    schema_path = (
        Path(__file__).resolve().parents[2] / "evaluation" / "trigger" / "profiles.schema.json"
    )
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    release = load_release(release_path())
    data = profile_data(release)

    assert Draft202012Validator(schema).is_valid(data)
    assert TriggerProfile.model_validate(data["profiles"][0])


def test_check_data_reports_exact_classifier_call_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    release = load_release(release_path())
    profiles = write_profiles(tmp_path / "profiles.json", profile_data(release))
    expected_calls = sum(
        len(skill.targets) * sum(prompt.skill == skill.name for prompt in release.prompts)
        for skill in release.skills
    )

    result = trigger_main(
        [
            "check-data",
            "--release",
            str(release_path()),
            "--profiles",
            str(profiles),
        ]
    )

    assert result == 0
    assert f"{expected_calls} classifier calls" in capsys.readouterr().out

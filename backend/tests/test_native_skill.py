import pytest
import yaml

from backend.app.compiler.native_skill import render_native_skill
from backend.app.compiler.spec_adapter import get_validated_spec
from backend.tests.skillspec_fixtures import load_valid_spec


@pytest.mark.parametrize(
    "platform,expected_path",
    [
        (
            "claude_code",
            ".claude/skills/ai-engineer/SKILL.md",
        ),
        (
            "codex",
            ".agents/skills/ai-engineer/SKILL.md",
        ),
    ],
)
def test_native_skill(platform, expected_path):
    spec = get_validated_spec(load_valid_spec())

    files = render_native_skill(spec, platform)

    assert expected_path in files

    content = files[expected_path]

    assert content.startswith("---\n")

    _, frontmatter, body = content.split("---", 2)

    metadata = yaml.safe_load(frontmatter)

    assert metadata["name"] == "ai-engineer"
    assert metadata["description"]
    assert len(metadata["description"]) <= 1024
    assert "AI Engineer" in body
    assert "## Guardrails" in body


def test_deterministic_output():
    spec = get_validated_spec(load_valid_spec())

    assert render_native_skill(
        spec, "codex"
    ) == render_native_skill(
        spec, "codex"
    )


def test_invalid_platform():
    spec = get_validated_spec(load_valid_spec())

    with pytest.raises(ValueError):
        render_native_skill(spec, "unknown")


@pytest.mark.parametrize(
    "name",
    ["../unsafe", "invalid/name", "", "a" * 65],
)
def test_invalid_skill_name(name):
    spec = get_validated_spec(load_valid_spec())
    spec["skill"]["name"] = name

    with pytest.raises(ValueError):
        render_native_skill(spec, "claude_code")
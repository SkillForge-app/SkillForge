import pytest

from backend.app.compiler.schema_loader import load_platform_schema


@pytest.mark.parametrize(
    "platform",
    [
        "../claude_code",
        "../../config",
        "..\\codex",
        "/codex",
        "C:\\codex",
        "codex.json",
        "",
        " ",
        "codex/other",
        "codex\x00",
    ],
)
def test_invalid_platform_name_rejected(platform):
    with pytest.raises(ValueError):
        load_platform_schema(platform)


@pytest.mark.parametrize(
    "platform",
    ["claude_code", "codex"],
)
def test_valid_platform_schema(platform):
    schema = load_platform_schema(platform)

    assert schema.name == platform
    assert schema.instruction_file
    assert schema.config_file


def test_unknown_platform():
    with pytest.raises(FileNotFoundError):
        load_platform_schema("unknown_platform")

import json

import pytest

from backend.app.compiler.compilers.claude_compiler import (
    ClaudeCompiler,
)
from backend.app.compiler.compilers.codex_compiler import (
    CodexCompiler,
)
from backend.app.compiler.package_validator import (
    PackageValidationError,
    validate_file_paths,
    validate_package,
    validate_skill_file,
)
from backend.tests.skillspec_fixtures import load_valid_spec


@pytest.mark.parametrize(
    "files,message",
    [
        ({123: "content"}, "Invalid filename"),
        ({"file.txt": 123}, "Invalid content"),
        ({"": "content"}, "Unsafe path"),
        ({".": "content"}, "Unsafe path"),
        ({"folder//file.txt": "content"}, "Unsafe path"),
        ({"file.txt ": "content"}, "Invalid path component"),
        ({"file.txt.": "content"}, "Invalid path component"),
    ],
)
def test_invalid_file_entries(files, message):
    with pytest.raises(
        PackageValidationError,
        match=message,
    ):
        validate_file_paths(files)


@pytest.mark.parametrize(
    "content,message",
    [
        ("", "Missing skill frontmatter"),
        (
            "---\nname: ai-engineer\n",
            "Invalid skill frontmatter",
        ),
        (
            "---\nname: [invalid\n---\nInstructions",
            "Invalid skill frontmatter",
        ),
        (
            "---\n- item\n---\nInstructions",
            "Invalid skill metadata",
        ),
        (
            "---\nname: 123\n"
            "description: Test\n---\nInstructions",
            "Invalid skill name",
        ),
        (
            "---\nname: INVALID_NAME\n"
            "description: Test\n---\nInstructions",
            "Invalid skill name",
        ),
        (
            f"---\nname: {'a' * 65}\n"
            "description: Test\n---\nInstructions",
            "Invalid skill name",
        ),
        (
            "---\nname: ai-engineer\n"
            "description: 123\n---\nInstructions",
            "Invalid skill description",
        ),
        (
            "---\nname: ai-engineer\n"
            "description: ''\n---\nInstructions",
            "Invalid skill description",
        ),
        (
            "---\nname: ai-engineer\n"
            f"description: {'a' * 1025}\n---\nInstructions",
            "Invalid skill description",
        ),
        (
            "---\nname: ai-engineer\n"
            "description: Test\n---\n   ",
            "Empty skill instructions",
        ),
    ],
)
def test_invalid_skill_metadata(content, message):
    with pytest.raises(
        PackageValidationError,
        match=message,
    ):
        validate_skill_file(
            ".claude/skills/ai-engineer/SKILL.md",
            content,
        )


@pytest.mark.parametrize(
    "config,message",
    [
        ([], "Invalid Claude configuration"),
        ({}, "Missing Claude permissions"),
        (
            {"permissions": []},
            "Missing Claude permissions",
        ),
        (
            {
                "permissions": {
                    "allow": "invalid",
                    "ask": [],
                    "deny": [],
                }
            },
            "Invalid permission rules: allow",
        ),
        (
            {
                "permissions": {
                    "allow": [],
                    "ask": [123],
                    "deny": [],
                }
            },
            "Invalid permission rules: ask",
        ),
        (
            {
                "permissions": {
                    "allow": [],
                    "ask": [],
                }
            },
            "Invalid permission rules: deny",
        ),
    ],
)
def test_invalid_claude_configuration(config, message):
    files = ClaudeCompiler().compile(load_valid_spec())

    files[".claude/settings.json"] = json.dumps(config)

    with pytest.raises(
        PackageValidationError,
        match=message,
    ):
        validate_package(files, "claude_code")


@pytest.mark.parametrize(
    "field,value,message",
    [
        (
            "approval_policy",
            "invalid",
            "Invalid Codex approval policy",
        ),
        (
            "sandbox_mode",
            "invalid",
            "Invalid Codex sandbox mode",
        ),
        (
            "web_search",
            "invalid",
            "Invalid Codex web search mode",
        ),
    ],
)
def test_invalid_codex_configuration(
    field, value, message
):
    files = CodexCompiler().compile(load_valid_spec())

    config = {
        "approval_policy": "on-request",
        "sandbox_mode": "read-only",
        "web_search": "disabled",
    }

    config[field] = value

    files[".codex/config.toml"] = "\n".join(
        f'{key} = "{item}"'
        for key, item in config.items()
    )

    with pytest.raises(
        PackageValidationError,
        match=message,
    ):
        validate_package(files, "codex")


@pytest.mark.parametrize(
    "platform,compiler,directory",
    [
        ("claude_code", ClaudeCompiler, ".claude/skills"),
        ("codex", CodexCompiler, ".agents/skills"),
    ],
)
def test_multiple_native_skills(
    platform, compiler, directory
):
    files = compiler().compile(load_valid_spec())

    files[f"{directory}/another-skill/SKILL.md"] = (
        "---\n"
        "name: another-skill\n"
        "description: Test\n"
        "---\n"
        "Instructions"
    )

    with pytest.raises(
        PackageValidationError,
        match="exactly one SKILL.md",
    ):
        validate_package(files, platform)


@pytest.mark.parametrize(
    "platform,compiler,directory",
    [
        ("claude_code", ClaudeCompiler, ".claude/skills"),
        ("codex", CodexCompiler, ".agents/skills"),
    ],
)
def test_invalid_native_skill_directory(
    platform, compiler, directory
):
    files = compiler().compile(load_valid_spec())

    original = f"{directory}/ai-engineer/SKILL.md"

    files[f"{directory}/nested/ai-engineer/SKILL.md"] = (
        files.pop(original)
    )

    with pytest.raises(
        PackageValidationError,
        match="Invalid skill directory structure",
    ):
        validate_package(files, platform)


@pytest.mark.parametrize(
    "field,message",
    [
        ("approval_policy", "Invalid Codex approval policy"),
        ("sandbox_mode", "Invalid Codex sandbox mode"),
        ("web_search", "Invalid Codex web search mode"),
    ],
)
@pytest.mark.parametrize(
    "invalid_value",
    [
        '["invalid"]',
        '{ invalid = true }',
        "123",
        "true",
    ],
)
def test_codex_configuration_rejects_invalid_types(
    field,
    message,
    invalid_value,
):
    files = CodexCompiler().compile(load_valid_spec())

    config = {
        "approval_policy": '"on-request"',
        "sandbox_mode": '"read-only"',
        "web_search": '"disabled"',
    }

    config[field] = invalid_value

    files[".codex/config.toml"] = "\n".join(
        f"{key} = {value}"
        for key, value in config.items()
    )

    with pytest.raises(
        PackageValidationError,
        match=message,
    ):
        validate_package(files, "codex")


@pytest.mark.parametrize(
    "field,message",
    [
        ("approval_policy", "Invalid Codex approval policy"),
        ("sandbox_mode", "Invalid Codex sandbox mode"),
        ("web_search", "Invalid Codex web search mode"),
    ],
)
@pytest.mark.parametrize(
    "invalid_value",
    [
        '["invalid"]',
        '{ invalid = true }',
        "123",
        "true",
    ],
)
def test_codex_configuration_rejects_invalid_types(
    field,
    message,
    invalid_value,
):
    files = CodexCompiler().compile(load_valid_spec())

    config = {
        "approval_policy": '"on-request"',
        "sandbox_mode": '"read-only"',
        "web_search": '"disabled"',
    }

    config[field] = invalid_value

    files[".codex/config.toml"] = "\n".join(
        f"{key} = {value}"
        for key, value in config.items()
    )

    with pytest.raises(
        PackageValidationError,
        match=message,
    ):
        validate_package(files, "codex")

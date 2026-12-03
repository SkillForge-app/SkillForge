import pytest

from backend.app.compiler.compilers.claude_compiler import (
    ClaudeCompiler,
)
from backend.app.compiler.compilers.codex_compiler import (
    CodexCompiler,
)
from backend.app.compiler.package_validator import (
    PackageValidationError,
    validate_package,
)
from backend.tests.skillspec_fixtures import load_valid_spec


def claude_package():
    return ClaudeCompiler().compile(load_valid_spec())


def codex_package():
    return CodexCompiler().compile(load_valid_spec())


def test_valid_claude_package():
    validate_package(
        claude_package(),
        "claude_code",
    )


def test_valid_codex_package():
    validate_package(
        codex_package(),
        "codex",
    )


def test_empty_package():
    with pytest.raises(PackageValidationError):
        validate_package({}, "claude_code")


def test_unsupported_platform():
    with pytest.raises(PackageValidationError):
        validate_package(
            claude_package(),
            "unknown",
        )


def test_missing_instruction_file():
    files = claude_package()
    del files["CLAUDE.md"]

    with pytest.raises(PackageValidationError):
        validate_package(files, "claude_code")


def test_missing_config_file():
    files = codex_package()
    del files[".codex/config.toml"]

    with pytest.raises(PackageValidationError):
        validate_package(files, "codex")


def test_missing_native_skill():
    files = claude_package()
    del files[".claude/skills/ai-engineer/SKILL.md"]

    with pytest.raises(PackageValidationError):
        validate_package(files, "claude_code")


@pytest.mark.parametrize(
    "filename",
    [
        "../unsafe.txt",
        "/absolute.txt",
        "C:/unsafe.txt",
        "..\\unsafe.txt",
        "folder/../unsafe.txt",
        "CON.txt",
        "folder/file:stream",
    ],
)
def test_unsafe_paths(filename):
    files = claude_package()
    files[filename] = "unsafe"

    with pytest.raises(PackageValidationError):
        validate_package(files, "claude_code")


def test_duplicate_case_insensitive_path():
    files = claude_package()
    files["claude.md"] = "duplicate"

    with pytest.raises(PackageValidationError):
        validate_package(files, "claude_code")


def test_conflicting_file_path():
    files = claude_package()
    files[".claude"] = "conflict"

    with pytest.raises(PackageValidationError):
        validate_package(files, "claude_code")


def test_empty_file():
    files = claude_package()
    files["CLAUDE.md"] = ""

    with pytest.raises(PackageValidationError):
        validate_package(files, "claude_code")


def test_invalid_json():
    files = claude_package()
    files[".claude/settings.json"] = "{invalid"

    with pytest.raises(PackageValidationError):
        validate_package(files, "claude_code")


def test_invalid_toml():
    files = codex_package()
    files[".codex/config.toml"] = "invalid ="

    with pytest.raises(PackageValidationError):
        validate_package(files, "codex")


def test_invalid_frontmatter():
    files = claude_package()

    files[".claude/skills/ai-engineer/SKILL.md"] = (
        "Invalid skill"
    )

    with pytest.raises(PackageValidationError):
        validate_package(files, "claude_code")


def test_skill_name_mismatch():
    files = codex_package()

    path = ".agents/skills/ai-engineer/SKILL.md"

    files[path] = (
        "---\n"
        "name: another-skill\n"
        "description: Test skill\n"
        "---\n"
        "# Instructions\n"
    )

    with pytest.raises(PackageValidationError):
        validate_package(files, "codex")
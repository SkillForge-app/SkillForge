import pytest

from backend.app.compiler.compilers import (
    claude_compiler,
    codex_compiler,
)
from backend.app.compiler.package_validator import (
    PackageValidationError,
)
from backend.tests.skillspec_fixtures import load_valid_spec


def test_claude_rejects_invalid_package(monkeypatch):
    monkeypatch.setattr(
        claude_compiler,
        "render_native_skill",
        lambda *args, **kwargs: {},
    )

    with pytest.raises(
        PackageValidationError,
        match="SKILL.md",
    ):
        claude_compiler.ClaudeCompiler().compile(
            load_valid_spec()
        )


def test_codex_rejects_invalid_package(monkeypatch):
    monkeypatch.setattr(
        codex_compiler,
        "render_native_skill",
        lambda *args, **kwargs: {},
    )

    with pytest.raises(
        PackageValidationError,
        match="SKILL.md",
    ):
        codex_compiler.CodexCompiler().compile(
            load_valid_spec()
        )


def test_claude_rejects_unsafe_output(monkeypatch):
    monkeypatch.setattr(
        claude_compiler,
        "render_native_skill",
        lambda *args, **kwargs: {"../unsafe.md": "unsafe"},
    )

    with pytest.raises(
        PackageValidationError,
        match="Unsafe path",
    ):
        claude_compiler.ClaudeCompiler().compile(
            load_valid_spec()
        )


def test_codex_rejects_unsafe_output(monkeypatch):
    monkeypatch.setattr(
        codex_compiler,
        "render_native_skill",
        lambda *args, **kwargs: {"../unsafe.md": "unsafe"},
    )

    with pytest.raises(
        PackageValidationError,
        match="Unsafe path",
    ):
        codex_compiler.CodexCompiler().compile(
            load_valid_spec()
        )
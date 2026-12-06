import json
import tomllib

import yaml

from backend.app.compiler.compilers.claude_compiler import (
    ClaudeCompiler,
)
from backend.app.compiler.compilers.codex_compiler import (
    CodexCompiler,
)
from backend.tests.skillspec_fixtures import load_valid_spec


def test_claude_complete_package():
    files = ClaudeCompiler().compile(load_valid_spec())

    assert "CLAUDE.md" in files
    assert ".claude/settings.json" in files
    assert ".claude/agents/ai-engineer.md" in files
    assert ".claude/commands/design-rag.md" in files

    skill_path = ".claude/skills/ai-engineer/SKILL.md"

    assert skill_path in files

    metadata = yaml.safe_load(
        files[skill_path].split("---", 2)[1]
    )

    assert metadata["name"] == "ai-engineer"
    assert metadata["description"]

    config = json.loads(
        files[".claude/settings.json"]
    )

    assert "permissions" in config


def test_codex_complete_package():
    files = CodexCompiler().compile(load_valid_spec())

    assert "AGENTS.md" in files
    assert ".codex/config.toml" in files

    skill_path = ".agents/skills/ai-engineer/SKILL.md"

    assert skill_path in files

    metadata = yaml.safe_load(
        files[skill_path].split("---", 2)[1]
    )

    assert metadata["name"] == "ai-engineer"
    assert metadata["description"]

    config = tomllib.loads(
        files[".codex/config.toml"]
    )

    assert "approval_policy" in config
    assert "sandbox_mode" in config


def test_claude_package_deterministic():
    compiler = ClaudeCompiler()
    spec = load_valid_spec()

    assert compiler.compile(spec) == compiler.compile(spec)


def test_codex_package_deterministic():
    compiler = CodexCompiler()
    spec = load_valid_spec()

    assert compiler.compile(spec) == compiler.compile(spec)
import pytest
from jinja2 import TemplateNotFound, UndefinedError

from backend.app.compiler.template_engine import render_template
from backend.app.compiler.spec_adapter import get_validated_spec
from backend.tests.skillspec_fixtures import load_valid_spec


def test_render_claude_template():
    spec = get_validated_spec(load_valid_spec())

    result = render_template(
        "claude_code/CLAUDE.md.j2",
        spec=spec,
        platform="Claude Code",
    )

    assert result.startswith("# AI Engineer")
    assert "**Platform:** Claude Code" in result
    assert "## Guardrails" in result
    assert "## Principles" in result


def test_render_codex_template():
    spec = get_validated_spec(load_valid_spec())

    result = render_template(
        "codex/AGENTS.md.j2",
        spec=spec,
        platform="OpenAI Codex",
    )

    assert result.startswith("# AI Engineer")
    assert "**Platform:** OpenAI Codex" in result


def test_deterministic_rendering():
    spec = get_validated_spec(load_valid_spec())

    context = {
        "spec": spec,
        "platform": "Claude Code",
    }

    first = render_template(
        "claude_code/CLAUDE.md.j2",
        **context,
    )

    second = render_template(
        "claude_code/CLAUDE.md.j2",
        **context,
    )

    assert first == second


def test_missing_template():
    with pytest.raises(TemplateNotFound):
        render_template("missing.md.j2")


def test_missing_context():
    with pytest.raises(UndefinedError):
        render_template("claude_code/CLAUDE.md.j2")


@pytest.mark.parametrize(
    ("template_name", "platform"),
    [
        ("claude_code/CLAUDE.md.j2", "Claude Code"),
        ("codex/AGENTS.md.j2", "OpenAI Codex"),
    ],
)
def test_markdown_preserves_code_characters(
    template_name, platform
):
    spec = get_validated_spec(load_valid_spec())

    text = 'Use `a < b && c > d` and "quoted text".'
    spec["skill"]["summary"] = text

    result = render_template(
        template_name,
        spec=spec,
        platform=platform,
    )

    assert text in result
    assert "&lt;" not in result
    assert "&gt;" not in result
    assert "&amp;" not in result


@pytest.mark.parametrize(
    "template_name",
    [
        "../secret.md.j2",
        "../../config.py",
        "/etc/passwd",
        "unknown.html",
        "unknown.md.j2",
        "claude_code/../shared/skill.md.j2",
    ],
)
def test_unapproved_template_rejected(template_name):
    with pytest.raises(TemplateNotFound):
        render_template(template_name)


@pytest.mark.parametrize(
    ("template_name", "expected"),
    [
        ("skill.md.j2", False),
        ("page.html", True),
        ("page.html.j2", True),
        ("unknown.txt", True),
        (None, True),
    ],
)
def test_template_autoescape_policy(template_name, expected):
    from backend.app.compiler.template_engine import template_autoescape

    assert template_autoescape(template_name) is expected

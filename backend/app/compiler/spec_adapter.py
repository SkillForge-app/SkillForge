from collections.abc import Mapping
from typing import Any

from backend.app.compiler.template_engine import render_template
from backend.app.spec.validator import validate_spec


PLATFORM_TEMPLATES = {
    "Claude Code": "claude_code/CLAUDE.md.j2",
    "OpenAI Codex": "codex/AGENTS.md.j2",
}


def get_validated_spec(
    data: Mapping[str, Any],
) -> dict[str, Any]:

    result = validate_spec(data)

    if not result.ok:
        errors = "\n".join(
            f"{issue.path}: {issue.message}"
            for issue in result.errors
        )
        raise ValueError(f"Invalid SkillSpec:\n{errors}")

    if result.spec is None:
        raise ValueError(
            "SkillSpec validation returned no specification."
        )

    return result.spec.model_dump(mode="json")


def render_skill(
    spec: dict[str, Any],
    platform: str,
) -> str:

    template_name = PLATFORM_TEMPLATES.get(platform)

    if template_name is None:
        raise ValueError(
            f"Unsupported compiler platform: {platform}"
        )

    content = render_template(
        template_name,
        spec=spec,
        platform=platform,
    )

    return content.rstrip("\n") + "\n"
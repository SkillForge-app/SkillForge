import re
from typing import Any

from backend.app.compiler.template_engine import render_template


SKILL_NAME_PATTERN = re.compile(
    r"[a-z0-9]+(?:-[a-z0-9]+)*"
)

SKILL_DIRECTORIES = {
    "claude_code": ".claude/skills",
    "codex": ".agents/skills",
}

PLATFORM_NAMES = {
    "claude_code": "Claude Code",
    "codex": "OpenAI Codex",
}


def build_skill_description(
    spec: dict[str, Any],
) -> str:

    summary = spec["skill"]["summary"]
    triggers = spec.get("triggers", {})

    parts = [summary]

    use_when = triggers.get("use_when", [])
    avoid_when = triggers.get("avoid_when", [])

    if use_when:
        parts.append(
            "Use when: " + "; ".join(use_when) + "."
        )

    if avoid_when:
        parts.append(
            "Not for: " + "; ".join(avoid_when) + "."
        )

    description = " ".join(" ".join(parts).split())

    if not description or len(description) > 1024:
        raise ValueError("Invalid skill description length.")

    return description


def render_native_skill(
    spec: dict[str, Any],
    platform: str,
) -> dict[str, str]:

    directory = SKILL_DIRECTORIES.get(platform)

    if directory is None:
        raise ValueError(
            f"Unsupported skill platform: {platform}"
        )

    name = spec["skill"]["name"]

    if (
        len(name) > 64
        or SKILL_NAME_PATTERN.fullmatch(name) is None
    ):
        raise ValueError(f"Invalid skill name: {name}")

    description = build_skill_description(spec)

    content = render_template(
        "shared/native_skill.md.j2",
        spec=spec,
        description=description,
        platform=PLATFORM_NAMES[platform],
    )

    return {
        f"{directory}/{name}/SKILL.md":
            content.rstrip("\n") + "\n"
    }
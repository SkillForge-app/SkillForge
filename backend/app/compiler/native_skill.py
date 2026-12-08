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
    description: str | None = None,
) -> str:
    if description is None:
        description = spec["skill"]["summary"]

    if not description.strip() or len(description) > 1024:
        raise ValueError("Invalid skill description length.")

    if re.search(r"<[^<>]+>", description):
        raise ValueError("Invalid skill description markup.")

    return description


def render_output_templates(
    spec: dict[str, Any],
    directory: str,
) -> dict[str, str]:
    files: dict[str, str] = {}

    for output in spec.get("outputs", []):
        template = output.get("template")

        if not template:
            continue

        if re.fullmatch(
            r"templates/[a-z0-9]+(?:-[a-z0-9]+)*[.]md",
            template,
        ) is None:
            raise ValueError("Invalid output template path.")

        title = output.get("title") or output["id"]
        lines = ["# " + " ".join(title.split())]

        for section in output.get("sections", []):
            lines.extend([
                "",
                "## " + " ".join(section.split()),
            ])

        filename = f"{directory}/{template}"

        if filename in files:
            raise ValueError("Duplicate output template path.")

        files[filename] = "\n".join(lines) + "\n"

    return files


def render_native_skill(
    spec: dict[str, Any],
    platform: str,
    *,
    description: str | None = None,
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

    description = build_skill_description(spec, description)

    content = render_template(
        "shared/native_skill.md.j2",
        spec=spec,
        description=description,
        platform=PLATFORM_NAMES[platform],
        include_output_templates=True,
    )

    skill_directory = f"{directory}/{name}"

    files = {
        f"{skill_directory}/SKILL.md":
            content.rstrip("\n") + "\n"
    }
    files.update(render_output_templates(spec, skill_directory))
    return files

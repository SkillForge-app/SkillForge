from pathlib import Path
from typing import Any

from jinja2 import (
    Environment,
    FileSystemLoader,
    StrictUndefined,
    TemplateNotFound,
    select_autoescape,
)


TEMPLATES_DIR = Path(__file__).parent / "templates"

ALLOWED_TEMPLATES = frozenset({
    "claude_code/CLAUDE.md.j2",
    "codex/AGENTS.md.j2",
    "shared/native_skill.md.j2",
    "shared/skill.md.j2",
})


template_autoescape = select_autoescape(
    enabled_extensions=("html", "htm", "xml"),
    disabled_extensions=("md.j2",),
    default_for_string=True,
    default=True,
)


environment = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    undefined=StrictUndefined,
    autoescape=template_autoescape,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
    newline_sequence="\n",
)


def render_template(
    template_name: str,
    **context: Any,
) -> str:
    """Render an approved compiler template deterministically."""

    if template_name not in ALLOWED_TEMPLATES:
        raise TemplateNotFound(template_name)

    template = environment.get_template(template_name)

    return template.render(**context)

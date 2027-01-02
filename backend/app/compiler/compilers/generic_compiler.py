import json
from collections.abc import Mapping
from typing import Any

from backend.app.compiler.base_compiler import AutonomyLevel, BaseCompiler
from backend.app.compiler.package_validator import validate_package
from backend.app.compiler.reference_files import add_reference_files
from backend.app.compiler.spec_adapter import get_validated_spec
from backend.app.compiler.template_engine import render_template


class GenericMarkdownCompiler(BaseCompiler):
    """Compile a SkillSpec into portable Generic Markdown instructions."""

    def compile(
        self,
        skill_spec: Mapping[str, Any],
        *,
        autonomy_level: AutonomyLevel = "medium",
        descriptions: Mapping[str, str] | None = None,
        reference_files: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        spec = get_validated_spec(skill_spec)

        if autonomy_level not in ("low", "medium", "high"):
            raise ValueError("Unsupported autonomy level.")

        content = render_template(
            "shared/skill.md.j2",
            spec=spec,
            platform="Generic Markdown",
        )

        manifest = {
            "platform": "generic",
            "name": spec["skill"]["name"],
            "version": spec["skill"]["version"],
            "instruction_file": "SKILL.md",
            "autonomy_level": autonomy_level,
        }

        files = {
            "SKILL.md": content.rstrip("\n") + "\n",
            "manifest.json": json.dumps(
                manifest, indent=2, sort_keys=True
            ) + "\n",
        }

        add_reference_files(files, spec, "generic", reference_files)

        validate_package(files, "generic", spec=spec)
        return files

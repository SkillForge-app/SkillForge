import json
from collections.abc import Mapping
from typing import Any

from backend.app.compiler.base_compiler import (
    AutonomyLevel,
    BaseCompiler,
)
from backend.app.compiler.claude_artifacts import (
    CAPABILITY_TO_CLAUDE,
    render_claude_artifacts,
)
from backend.app.compiler.native_skill import render_native_skill
from backend.app.compiler.package_validator import validate_package
from backend.app.compiler.reference_files import add_reference_files
from backend.app.compiler.platform_schema import CLAUDE_CODE_SCHEMA
from backend.app.compiler.spec_adapter import (
    get_validated_spec,
    render_skill,
)


class ClaudeCompiler(BaseCompiler):
    """Compile SkillSpec into Claude Code files."""

    def compile(
        self,
        skill_spec: Mapping[str, Any],
        *,
        autonomy_level: AutonomyLevel = "medium",
        descriptions: Mapping[str, str] | None = None,
        reference_files: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        spec = get_validated_spec(skill_spec)

        content = render_skill(spec, "Claude Code")
        tools = spec.get("tools", {})

        allow = []
        ask = []

        for capability in tools.get("required", []):
            mapped = CAPABILITY_TO_CLAUDE.get(capability, [])

            if capability in {
                "filesystem_write",
                "terminal",
                "code_execution",
            }:
                ask.extend(mapped)
            else:
                allow.extend(mapped)

        for capability in tools.get("optional", []):
            ask.extend(
                CAPABILITY_TO_CLAUDE.get(capability, [])
            )

        permissions = {
            "permissions": {
                "allow": sorted(set(allow)),
                "ask": sorted(set(ask)),
                "deny": [],
            }
        }

        files = {
            CLAUDE_CODE_SCHEMA.instruction_file: content,
            CLAUDE_CODE_SCHEMA.config_file: json.dumps(
                permissions,
                indent=2,
            ) + "\n",
        }

        files.update(render_claude_artifacts(spec))

        files.update(
            render_native_skill(
                spec, "claude_code",
                description=(descriptions or {}).get("claude"),
            )
        )

        add_reference_files(files, spec, "claude_code", reference_files)

        validate_package(files, "claude_code", spec=spec)

        return files
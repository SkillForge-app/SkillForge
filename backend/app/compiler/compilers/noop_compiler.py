from collections.abc import Mapping
from typing import Any

from backend.app.compiler.base_compiler import (
    AutonomyLevel,
    BaseCompiler,
)


class NoOpCompiler(BaseCompiler):
    """A compiler that generates no files."""

    def compile(
        self,
        skill_spec: Mapping[str, Any],
        *,
        autonomy_level: AutonomyLevel = "medium",
        descriptions: Mapping[str, str] | None = None,
        reference_files: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        return {}
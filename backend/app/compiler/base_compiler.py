from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any, Literal


AutonomyLevel = Literal["low", "medium", "high"]


class BaseCompiler(ABC):
    """Base interface for SkillSpec platform compilers."""

    @abstractmethod
    def compile(
        self,
        skill_spec: Mapping[str, Any],
        *,
        autonomy_level: AutonomyLevel = "medium",
        descriptions: Mapping[str, str] | None = None,
        reference_files: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        """Compile a SkillSpec into platform-specific files.

        `reference_files`: the Markdown of each `knowledge.references[].file` (the AI design
        step's StepResult.reference_files). A package whose spec lists a reference without one
        is refused (PackageValidationError).
        """
        raise NotImplementedError

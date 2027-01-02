"""Reference files in a package: the Markdown AI's design step wrote for each
`knowledge.references[]` of a spec (StepResult.reference_files), at the path the spec gives it.

    add_reference_files(files, spec, "claude_code", spec_version.reference_files)
    validate_package(files, "claude_code", spec=spec)   # refuses a package that lacks one

Where a package holds them (reference_directories):
- the package root, for the files that name references there: CLAUDE.md, AGENTS.md,
  INSTRUCTIONS.md, the generic SKILL.md, and Claude Code's subagent and slash commands;
- a native skill's own folder too (.claude/skills/<name>/, .agents/skills/<name>/): its SKILL.md
  lists the same `references/<id>.md`, and a skill reads paths relative to its folder.
"""

import copy
from collections.abc import Mapping
from typing import Any

from backend.app.compiler.native_skill import SKILL_DIRECTORIES


def reference_paths(spec: Mapping[str, Any]) -> list[str]:
    """`knowledge.references[].file` of the spec, in order (references/<id>.md)."""
    knowledge = spec.get("knowledge") or {}
    return [reference["file"] for reference in knowledge.get("references") or []]


def reference_directories(spec: Mapping[str, Any], platform: str) -> list[str]:
    """The folders of the package that hold the reference files ("" is the package root)."""
    directories = [""]
    if platform in SKILL_DIRECTORIES:
        directories.append(f"{SKILL_DIRECTORIES[platform]}/{spec['skill']['name']}")
    return directories


def expected_reference_files(spec: Mapping[str, Any], platform: str) -> list[str]:
    """Every path the package must hold a reference file at."""
    return [
        f"{directory}/{path}" if directory else path
        for directory in reference_directories(spec, platform)
        for path in reference_paths(spec)
    ]


def add_reference_files(
    files: dict[str, str],
    spec: Mapping[str, Any],
    platform: str,
    reference_files: Mapping[str, str] | None,
) -> None:
    """Add the Markdown of each of the spec's references under every reference directory.

    Only the spec's own references are added (other keys are ignored). A reference without
    Markdown is left out: validate_package(..., spec=spec) then refuses the package."""
    given = reference_files or {}
    for path in reference_paths(spec):
        content = given.get(path)
        if not isinstance(content, str) or not content.strip():
            continue
        text = content if content.endswith("\n") else content + "\n"
        for directory in reference_directories(spec, platform):
            files[f"{directory}/{path}" if directory else path] = text


def without_references(spec: Mapping[str, Any]) -> dict[str, Any]:
    """A copy of the spec that lists no reference files: no `knowledge.references` and no
    procedure `uses`. Its sources stay (an unused source is only a warning). For packages built
    where no reference file is stored (the registry's own versions), so the package never names
    a file it does not hold."""
    data = copy.deepcopy(dict(spec))
    data.setdefault("knowledge", {})["references"] = []
    for procedure in data.get("procedures") or []:
        procedure["uses"] = []
    return data

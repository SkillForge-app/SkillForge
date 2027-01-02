"""Reference files in packages: the compilers write the Markdown AI's design step gave for each
`knowledge.references[]`, and the package check refuses a package that lacks one."""

import asyncio
from zipfile import ZipFile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml

from backend.app.cli.compile import compile_skill
from backend.app.compiler.package_validator import PackageValidationError, validate_package
from backend.app.compiler.reference_files import (
    add_reference_files,
    expected_reference_files,
    reference_paths,
    without_references,
)
from backend.app.pipeline import core_adapter
from backend.app.pipeline.runner import RunState, start
from backend.app.services.compilation_service import COMPILERS
from backend.app.spec.validator import validate_spec
from backend.tests.pipeline_stubs import ScriptedPipeline, analyzed, ok, valid_spec
from backend.tests.reference_fixtures import REFERENCE_FILES, spec_with_references

PLATFORMS = ["claude_code", "codex", "chatgpt", "generic"]
SKILL_FOLDERS = {
    "claude_code": ".claude/skills/ai-engineer",
    "codex": ".agents/skills/ai-engineer",
}


def test_the_reference_spec_is_valid() -> None:
    result = validate_spec(spec_with_references())
    assert result.ok, result.errors


def test_expected_paths_are_the_root_and_a_native_skill_folder() -> None:
    spec = spec_with_references()
    assert reference_paths(spec) == list(REFERENCE_FILES)
    assert expected_reference_files(spec, "chatgpt") == list(REFERENCE_FILES)
    assert expected_reference_files(spec, "claude_code") == [
        *REFERENCE_FILES,
        *(f".claude/skills/ai-engineer/{path}" for path in REFERENCE_FILES),
    ]
    assert expected_reference_files(valid_spec(), "codex") == []


def test_add_reference_files_keeps_only_the_specs_own_and_skips_blank_ones() -> None:
    spec = spec_with_references()
    files: dict[str, str] = {}
    add_reference_files(
        files,
        spec,
        "generic",
        {
            "references/rag-patterns.md": "# RAG",  # no final newline: one is added
            "references/evaluation-checklist.md": "  \n",
            "references/not-listed.md": "# Not listed",
        },
    )
    assert files == {"references/rag-patterns.md": "# RAG\n"}


@pytest.mark.parametrize("platform", PLATFORMS)
def test_every_compiler_writes_the_reference_files(platform: str) -> None:
    spec = spec_with_references()
    files = COMPILERS[platform]().compile(spec, reference_files=REFERENCE_FILES)
    for path, text in REFERENCE_FILES.items():
        assert files[path] == text
        if platform in SKILL_FOLDERS:
            assert files[f"{SKILL_FOLDERS[platform]}/{path}"] == text
    validate_package(files, platform, spec=spec)
    # Deterministic, like every other file of a package.
    assert files == COMPILERS[platform]().compile(spec, reference_files=REFERENCE_FILES)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_a_compiler_refuses_a_missing_reference_file(platform: str) -> None:
    spec = spec_with_references()
    one_missing = {"references/rag-patterns.md": REFERENCE_FILES["references/rag-patterns.md"]}
    with pytest.raises(PackageValidationError, match="Missing reference file: .*evaluation-checklist.md"):
        COMPILERS[platform]().compile(spec, reference_files=one_missing)
    with pytest.raises(PackageValidationError, match="Missing reference file"):
        COMPILERS[platform]().compile(spec)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_the_package_check_refuses_a_missing_or_empty_reference(platform: str) -> None:
    spec = spec_with_references()
    files = COMPILERS[platform]().compile(spec, reference_files=REFERENCE_FILES)
    for path in expected_reference_files(spec, platform):
        emptied = {**files, path: " \n"}
        # An empty file is refused by the package's own empty-file check, before this one.
        with pytest.raises(PackageValidationError, match=f"(Empty file|Missing reference file): {path}"):
            validate_package(emptied, platform, spec=spec)
        removed = {name: text for name, text in files.items() if name != path}
        with pytest.raises(PackageValidationError, match=f"Missing reference file: {path}"):
            validate_package(removed, platform, spec=spec)


def test_without_references_lists_no_file_and_leaves_the_spec_alone() -> None:
    spec = spec_with_references()
    trimmed = without_references(spec)
    assert trimmed["knowledge"]["references"] == []
    assert all(procedure["uses"] == [] for procedure in trimmed["procedures"])
    assert trimmed["sources"] == spec["sources"]
    assert spec["knowledge"]["references"]  # a copy: the stored spec is unchanged
    assert validate_spec(trimmed).ok
    files = COMPILERS["claude_code"]().compile(trimmed)
    assert not any("references/" in path for path in files)


def test_the_runner_keeps_only_the_listed_reference_files() -> None:
    pipeline = ScriptedPipeline(
        analyze=ok("analyze", analyzed()),
        design=ok(
            "design",
            spec_with_references(),
            reference_files={**REFERENCE_FILES, "references/not-listed.md": "# Not listed\n"},
        ),
    )
    state = asyncio.run(start(pipeline, RunState(), "text", ["claude"]))
    assert state.status == "completed"
    assert state.reference_files == REFERENCE_FILES


def test_the_runner_has_no_reference_files_when_the_design_is_not_ok() -> None:
    pipeline = ScriptedPipeline(
        analyze=ok("analyze", analyzed()),
        design=ok("design", {"not": "a spec"}, reference_files=dict(REFERENCE_FILES)),
    )
    state = asyncio.run(start(pipeline, RunState(), "text", ["claude"]))
    assert state.status != "completed"
    assert state.reference_files == {}


def _result(**extra):
    usage = SimpleNamespace(model_dump=lambda mode: {"calls": 1, "cost_usd": 0.01})
    return SimpleNamespace(
        step="design",
        status="ok",
        value=None,
        user_message=None,
        error_code=None,
        issues=[],
        usage=usage,
        **extra,
    )


def test_the_adapter_carries_the_ai_reference_files() -> None:
    outcome = core_adapter._outcome(_result(reference_files=dict(REFERENCE_FILES)))
    assert outcome.reference_files == REFERENCE_FILES
    # An ai/ package from before reference files (pipeline_version 0.1) gives none.
    assert core_adapter._outcome(_result()).reference_files == {}


def test_the_cli_reads_reference_files_next_to_the_spec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "backend.app.cli.compile.ensure_manual_spec_safe",
        Mock(return_value={"conditions": [], "usage": {"cost_usd": 0.0}}),
    )
    source = tmp_path / "skill" / "skillspec.yaml"
    source.parent.mkdir()
    source.write_text(yaml.safe_dump(spec_with_references(), sort_keys=False), encoding="utf-8")

    with pytest.raises(PackageValidationError, match="Missing reference file"):
        compile_skill(source, "claude", tmp_path / "missing.zip")

    (source.parent / "references").mkdir()
    for path, text in REFERENCE_FILES.items():
        (source.parent / path).write_text(text, encoding="utf-8")
    package = tmp_path / "skill.zip"
    compile_skill(source, "claude", package)

    with ZipFile(package) as archive:
        names = set(archive.namelist())
        assert set(REFERENCE_FILES) <= names
        assert archive.read("references/rag-patterns.md").decode("utf-8") == (
            REFERENCE_FILES["references/rag-patterns.md"]
        )

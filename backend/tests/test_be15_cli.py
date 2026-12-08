from pathlib import Path
from zipfile import ZipFile, ZipInfo
from unittest.mock import AsyncMock, Mock

import pytest

from backend.app.cli.main import main
from backend.app.cli.compile import compile_skill
from backend.app.cli.install import install_skill
from backend.app.cli import create
from backend.app.pipeline.runner import RunState


SPEC = Path(__file__).parent / "fixtures" / "skillspec.yaml"


@pytest.fixture(autouse=True)
def mock_cli_screening(monkeypatch):
    screen = Mock(
        return_value={
            "conditions": [],
            "usage": {"cost_usd": 0.02},
        }
    )

    monkeypatch.setattr(
        "backend.app.cli.compile.ensure_manual_spec_safe",
        screen,
    )

    return screen



@pytest.mark.parametrize("platform", ["claude", "codex"])
def test_compile_and_install(platform, tmp_path):
    package = tmp_path / "skill.zip"
    destination = tmp_path / "project"
    destination.mkdir()

    compile_skill(SPEC, platform, package)

    installed = install_skill(package, destination)

    assert installed
    assert all(path.is_file() for path in installed)

    with ZipFile(package) as archive:
        assert archive.testzip() is None

        for name in archive.namelist():
            assert (
                destination / name
            ).read_bytes() == archive.read(name)


@pytest.mark.parametrize("platform", ["claude", "codex"])
def test_deterministic_compilation(platform, tmp_path):
    first = tmp_path / "first.zip"
    second = tmp_path / "second.zip"

    compile_skill(SPEC, platform, first)
    compile_skill(SPEC, platform, second)

    assert first.read_bytes() == second.read_bytes()


def test_compile_does_not_overwrite(tmp_path):
    output = tmp_path / "skill.zip"
    output.write_bytes(b"original")

    with pytest.raises(FileExistsError):
        compile_skill(SPEC, "claude", output)

    assert output.read_bytes() == b"original"


def test_invalid_spec(tmp_path):
    source = tmp_path / "invalid.json"
    source.write_text("{}")

    output = tmp_path / "skill.zip"

    assert main([
        "compile",
        str(source),
        "--platform", "claude",
        "--output", str(output),
    ]) == 1

    assert not output.exists()


@pytest.mark.parametrize("filename", [
    "../escape.txt",
    "/absolute.txt",
    "C:/escape.txt",
    "folder/../../escape.txt",
    "folder\\escape.txt",
])
def test_unsafe_archive_path(filename, tmp_path):
    package = tmp_path / "unsafe.zip"
    destination = tmp_path / "project"
    destination.mkdir()

    with ZipFile(package, "w") as archive:
        archive.writestr(filename, "test")

    with pytest.raises(ValueError):
        install_skill(package, destination)

    assert not list(destination.iterdir())


def test_archive_symbolic_link(tmp_path):
    package = tmp_path / "link.zip"
    destination = tmp_path / "project"
    destination.mkdir()

    entry = ZipInfo("link")
    entry.create_system = 3
    entry.external_attr = 0o120777 << 16

    with ZipFile(package, "w") as archive:
        archive.writestr(entry, "../outside")

    with pytest.raises(ValueError):
        install_skill(package, destination)

    assert not list(destination.iterdir())


def test_install_does_not_overwrite(tmp_path):
    package = tmp_path / "skill.zip"
    destination = tmp_path / "project"
    destination.mkdir()

    compile_skill(SPEC, "claude", package)

    existing = destination / "CLAUDE.md"
    existing.write_text("original")

    with pytest.raises(FileExistsError):
        install_skill(package, destination)

    assert existing.read_text() == "original"
    assert list(destination.iterdir()) == [existing]


def test_duplicate_archive_paths(tmp_path):
    package = tmp_path / "duplicate.zip"
    destination = tmp_path / "project"
    destination.mkdir()

    with ZipFile(package, "w") as archive:
        archive.writestr("SKILL.md", "first")
        archive.writestr("skill.md", "second")

    with pytest.raises(ValueError):
        install_skill(package, destination)


def test_invalid_zip(tmp_path):
    package = tmp_path / "invalid.zip"
    package.write_text("invalid archive")

    assert main([
        "install", str(package),
        "--destination", str(tmp_path),
    ]) == 1


def test_blocked_creation_has_no_output(
    tmp_path, monkeypatch
):
    output = tmp_path / "skill.json"

    monkeypatch.setattr(
        create, "get_pipeline", Mock()
    )

    monkeypatch.setattr(
        create,
        "start",
        AsyncMock(
            return_value=RunState(
                status="blocked",
                user_message="Request blocked",
            )
        ),
    )

    with pytest.raises(ValueError, match="Request blocked"):
        create.create_skill(
            "Test request", "claude", output
        )

    assert not output.exists()


def test_create_does_not_overwrite(
    tmp_path, monkeypatch
):
    output = tmp_path / "skill.json"
    output.write_text("original")

    pipeline = Mock()

    monkeypatch.setattr(
        create, "get_pipeline", pipeline
    )

    with pytest.raises(FileExistsError):
        create.create_skill(
            "Test request", "claude", output
        )

    pipeline.assert_not_called()
    assert output.read_text() == "original"


def test_empty_request(tmp_path):
    output = tmp_path / "skill.json"

    assert main([
        "create", " ",
        "--platform", "claude",
        "--output", str(output),
    ]) == 1

    assert not output.exists()


@pytest.mark.parametrize("filename", [
    ".git/hooks/pre-commit",
    ".env",
    "setup.py",
    ".claude/settings.local.json",
    ".codex/unexpected.toml",
])
def test_unexpected_package_files(filename, tmp_path):
    package = tmp_path / "skill.zip"
    destination = tmp_path / "project"
    destination.mkdir()

    compile_skill(SPEC, "claude", package)

    with ZipFile(package, "a") as archive:
        archive.writestr(filename, "unexpected")

    with pytest.raises(ValueError):
        install_skill(package, destination)

    assert not list(destination.iterdir())


def test_install_requires_valid_platform_package(tmp_path):
    package = tmp_path / "invalid.zip"
    destination = tmp_path / "project"
    destination.mkdir()

    with ZipFile(package, "w") as archive:
        archive.writestr("README.md", "Not a skill")

    with pytest.raises(ValueError):
        install_skill(package, destination)

    assert not list(destination.iterdir())


@pytest.mark.parametrize("platform", ["claude", "codex"])
def test_successful_creation(platform, tmp_path, monkeypatch):
    import json
    from backend.app.spec.validator import load_spec

    spec = load_spec(SPEC).model_dump(mode="json")
    output = tmp_path / "skill.json"

    monkeypatch.setattr(create, "get_pipeline", Mock())

    monkeypatch.setattr(
        create, "start",
        AsyncMock(return_value=RunState(
            status="completed",
            spec=spec,
        )),
    )

    assert main([
        "create", "Python assistant",
        "--platform", platform,
        "-o", str(output),
    ]) == 0

    assert json.loads(output.read_text()) == spec


@pytest.mark.parametrize("final_status", ["completed", "blocked"])
def test_create_clarification(
    final_status, tmp_path, monkeypatch
):
    from backend.app.spec.validator import load_spec

    spec = load_spec(SPEC).model_dump(mode="json")
    output = tmp_path / "skill.json"

    monkeypatch.setattr(create, "get_pipeline", Mock())

    monkeypatch.setattr(
        create, "start",
        AsyncMock(return_value=RunState(
            status="needs_input",
            analyzed={
                "questions": [
                    {"id": "q1", "text": "Target audience?"},
                    {"id": "q2", "text": "Output format?"},
                ]
            },
        )),
    )

    responses = iter(["Developers", ""])

    monkeypatch.setattr(
        "builtins.input",
        lambda prompt: next(responses),
    )

    clarify = AsyncMock(return_value=RunState(
        status=final_status,
        spec=spec if final_status == "completed" else None,
    ))

    monkeypatch.setattr(create, "answer", clarify)

    result = main([
        "create", "Python assistant",
        "--platform", "claude",
        "-o", str(output),
    ])

    clarify.assert_awaited_once()

    assert clarify.call_args.args[2] == [
        {"question_id": "q1", "text": "Developers"},
        {"question_id": "q2", "text": None},
    ]

    assert result == (0 if final_status == "completed" else 1)
    assert output.exists() == (final_status == "completed")


def test_ai_unavailable(tmp_path, monkeypatch):
    from backend.app.pipeline.core_adapter import PipelineUnavailable

    output = tmp_path / "skill.json"

    monkeypatch.setattr(
        create, "get_pipeline",
        Mock(side_effect=PipelineUnavailable("Unavailable")),
    )

    assert main([
        "create", "Python assistant",
        "--platform", "claude",
        "-o", str(output),
    ]) == 1

    assert not output.exists()


@pytest.mark.parametrize("platform", ["claude", "codex"])
def test_cli_matches_shared_compiler(platform, tmp_path):
    from backend.app.compiler.compilers.claude_compiler import ClaudeCompiler
    from backend.app.compiler.compilers.codex_compiler import CodexCompiler
    from backend.app.spec.validator import load_spec

    compiler = {
        "claude": ClaudeCompiler,
        "codex": CodexCompiler,
    }[platform]()

    expected = compiler.compile(
        load_spec(SPEC).model_dump(mode="json")
    )

    output = tmp_path / "skill.zip"

    compile_skill(SPEC, platform, output)

    with ZipFile(output) as archive:
        actual = {
            name: archive.read(name).decode("utf-8")
            for name in archive.namelist()
        }

    assert actual == expected


@pytest.mark.parametrize("status", [422, 429, 503])
@pytest.mark.parametrize("platform", ["claude", "codex"])
def test_be14_cli_rejected_compile_has_no_output(
    status, platform, tmp_path, monkeypatch, mock_cli_screening
):
    from fastapi import HTTPException

    mock_cli_screening.side_effect = HTTPException(
        status_code=status,
        detail={
            "code": "test_rejection",
            "message": "Safety screening rejected.",
        },
    )

    compiler = Mock()

    monkeypatch.setattr(
        "backend.app.cli.compile.ClaudeCompiler",
        compiler,
    )

    monkeypatch.setattr(
        "backend.app.cli.compile.CodexCompiler",
        compiler,
    )

    output = tmp_path / "packages" / "skill.zip"

    result = main([
        "compile",
        str(SPEC),
        "--platform", platform,
        "-o", str(output),
    ])

    assert result == 1
    assert not output.exists()
    assert not output.parent.exists()

    mock_cli_screening.assert_called_once()
    compiler.assert_not_called()


def test_be14_cli_allowed_compile(
    tmp_path, mock_cli_screening
):
    mock_cli_screening.return_value = {
        "conditions": ["privacy_protection"],
        "usage": {"cost_usd": 0.02},
    }

    output = tmp_path / "skill.zip"

    compile_skill(SPEC, "claude", output)

    mock_cli_screening.assert_called_once()
    assert output.is_file()


def test_be14_cli_existing_output_does_not_screen(
    tmp_path, mock_cli_screening
):
    output = tmp_path / "skill.zip"
    output.write_bytes(b"original")

    with pytest.raises(FileExistsError):
        compile_skill(SPEC, "claude", output)

    mock_cli_screening.assert_not_called()
    assert output.read_bytes() == b"original"

from uuid import uuid4

import pytest

from backend.app.core.config import settings
from backend.app.services.output_cleanup import (
    cleanup_compilation_output,
)


@pytest.fixture
def artifacts_root(tmp_path, monkeypatch):
    root = tmp_path / "artifacts"
    root.mkdir()

    monkeypatch.setattr(
        settings,
        "ARTIFACTS_DIR",
        root,
    )

    return root


def test_cleanup_removes_compilation_files(artifacts_root):
    compilation_id = uuid4()

    output_dir = artifacts_root / str(compilation_id)
    output_dir.mkdir()

    (output_dir / "CLAUDE.md").write_text(
        "Incomplete output",
        encoding="utf-8",
    )

    cleanup_compilation_output(compilation_id)

    assert not output_dir.exists()


def test_cleanup_removes_workspace_files(artifacts_root):
    compilation_id = uuid4()

    workspace = (
        artifacts_root
        / "workspaces"
        / str(compilation_id)
    )

    workspace.mkdir(parents=True)

    (workspace / "AGENTS.md").write_text(
        "Incomplete workspace",
        encoding="utf-8",
    )

    cleanup_compilation_output(compilation_id)

    assert not workspace.exists()


def test_cleanup_preserves_other_compilations(artifacts_root):
    first_id = uuid4()
    second_id = uuid4()

    first_dir = artifacts_root / str(first_id)
    second_dir = artifacts_root / str(second_id)

    first_dir.mkdir()
    second_dir.mkdir()

    protected_file = second_dir / "CLAUDE.md"

    protected_file.write_text(
        "Valid output",
        encoding="utf-8",
    )

    cleanup_compilation_output(first_id)

    assert not first_dir.exists()
    assert second_dir.exists()
    assert protected_file.read_text(
        encoding="utf-8"
    ) == "Valid output"


def test_cleanup_handles_missing_directories(artifacts_root):
    compilation_id = uuid4()

    cleanup_compilation_output(compilation_id)

    assert artifacts_root.exists()


def test_cleanup_is_idempotent(artifacts_root):
    compilation_id = uuid4()

    output_dir = artifacts_root / str(compilation_id)
    output_dir.mkdir()

    cleanup_compilation_output(compilation_id)
    cleanup_compilation_output(compilation_id)

    assert not output_dir.exists()


def test_cleanup_rejects_unsafe_path(
    artifacts_root,
    tmp_path,
):
    compilation_id = uuid4()

    external_dir = tmp_path / "protected"
    external_dir.mkdir()

    protected_file = external_dir / "important.txt"

    protected_file.write_text(
        "Do not delete",
        encoding="utf-8",
    )

    unsafe_path = artifacts_root / str(compilation_id)

    try:
        unsafe_path.symlink_to(
            external_dir,
            target_is_directory=True,
        )

    except OSError:
        pytest.skip(
            "Symbolic links are unavailable on this system"
        )

    with pytest.raises(ValueError, match="Unsafe cleanup path"):
        cleanup_compilation_output(compilation_id)

    assert protected_file.exists()
    assert unsafe_path.is_symlink()
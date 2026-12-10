import hashlib
import io
import zipfile
from uuid import uuid4

import pytest

from backend.app.services.package_builder import build_package
from backend.app.services.package_preview import (
    build_installation,
    build_preview,
)


def test_preview_matches_zip():
    files = {
        "SKILL.md": "# مرحبا\n".encode("utf-8"),
        "templates/example.md": b"# Example\n",
        "manifest.json": b"{}",
    }
    package = build_package(files)
    result = build_preview(
        uuid4(), "generic", package.checksum, files
    )

    assert result.checksum == package.checksum
    assert result.file_count == len(files)

    with zipfile.ZipFile(io.BytesIO(package.data)) as archive:
        assert {f.path for f in result.files} == set(archive.namelist())

        for entry in result.files:
            data = archive.read(entry.path)
            assert entry.content == data.decode("utf-8")
            assert entry.size_bytes == len(data)
            assert entry.checksum == hashlib.sha256(data).hexdigest()


def test_binary_preview():
    result = build_preview(
        uuid4(), "generic", "checksum", {"binary": b"\xff"}
    )
    assert result.files[0].content is None
    assert result.files[0].encoding is None


@pytest.mark.parametrize(
    "platform,path,destination",
    [
        (
            "claude_code",
            ".claude/skills/example/SKILL.md",
            ".claude/skills/example",
        ),
        (
            "codex",
            ".agents/skills/example/SKILL.md",
            ".agents/skills/example",
        ),
        ("chatgpt", "INSTRUCTIONS.md", None),
        ("generic", "SKILL.md", None),
    ],
)
def test_installation(platform, path, destination):
    result = build_installation(
        uuid4(), platform, {path: b"# Example"}
    )
    assert result.destination_path == destination
    assert result.steps
    assert result.target_platform == platform


@pytest.mark.parametrize(
    "platform",
    ["claude_code", "codex", "chatgpt", "generic", "unknown"],
)
def test_missing_installation_files(platform):
    with pytest.raises(ValueError):
        build_installation(uuid4(), platform, {})

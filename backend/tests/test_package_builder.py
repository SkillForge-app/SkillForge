import hashlib
import io
import zipfile

import pytest

from backend.app.services.package_builder import (
    MAX_PACKAGE_BYTES,
    PackageBuildError,
    build_package,
)


def test_package_contents_and_checksum():
    files = {
        "AGENTS.md": b"Instructions",
        ".agents/skills/example/SKILL.md": b"Skill",
    }

    package = build_package(files)

    assert package.checksum == hashlib.sha256(package.data).hexdigest()
    assert package.size_bytes == len(package.data)
    assert package.file_count == 2

    with zipfile.ZipFile(io.BytesIO(package.data)) as archive:
        assert archive.testzip() is None

        for name, content in files.items():
            assert archive.read(name) == content


def test_package_is_deterministic():
    first = build_package({"b.md": b"B", "a.md": b"A"})
    second = build_package({"a.md": b"A", "b.md": b"B"})

    assert first.data == second.data
    assert first.checksum == second.checksum


def test_empty_package_rejected():
    with pytest.raises(PackageBuildError):
        build_package({})


@pytest.mark.parametrize(
    "name",
    [
        "../secret.txt",
        "/absolute.txt",
        "C:/secret.txt",
        "folder/../../secret.txt",
        "folder\\secret.txt",
        "",
        "folder//file.txt",
        "folder/./file.txt",
        "file.txt:stream",
    ],
)
def test_unsafe_paths_rejected(name):
    with pytest.raises(PackageBuildError):
        build_package({name: b"content"})


def test_case_insensitive_duplicates_rejected():
    with pytest.raises(PackageBuildError):
        build_package({"README.md": b"A", "readme.md": b"B"})


def test_file_directory_conflict_rejected():
    with pytest.raises(PackageBuildError):
        build_package({"folder": b"A", "folder/file.md": b"B"})


def test_oversized_package_rejected():
    with pytest.raises(PackageBuildError):
        build_package({"large.txt": b"x" * (MAX_PACKAGE_BYTES + 1)})

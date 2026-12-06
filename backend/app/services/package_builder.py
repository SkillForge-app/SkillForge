"""BE-10: Build deterministic skill packages with SHA-256 integrity."""

import hashlib
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath

from backend.app.services.artifact_download import build_zip


MAX_PACKAGE_BYTES = 20 * 1024 * 1024


class PackageBuildError(ValueError):
    """Invalid or oversized skill package."""


@dataclass(frozen=True, slots=True)
class BuiltPackage:
    data: bytes
    checksum: str
    size_bytes: int
    file_count: int


def build_package(files: dict[str, bytes]) -> BuiltPackage:
    """Create a deterministic ZIP and calculate its SHA-256."""

    if not files:
        raise PackageBuildError("Package cannot be empty")

    seen: set[str] = set()
    total_size = 0

    for name, content in files.items():
        path = PurePosixPath(name)
        windows_path = PureWindowsPath(name)

        if (
            not name
            or path.is_absolute()
            or windows_path.drive
            or "\\" in name
            or "\x00" in name
            or any(part in ("", ".", "..") for part in name.split("/"))
            or ":" in name
        ):
            raise PackageBuildError(f"Unsafe package path: {name}")

        normalized = name.casefold()

        if normalized in seen:
            raise PackageBuildError(f"Duplicate package path: {name}")

        seen.add(normalized)

        if not isinstance(content, bytes):
            raise PackageBuildError("Package content must be bytes")

        total_size += len(content)

        if total_size > MAX_PACKAGE_BYTES:
            raise PackageBuildError("Package exceeds size limit")

    for name in seen:
        parts = name.split("/")

        for index in range(1, len(parts)):
            if "/".join(parts[:index]) in seen:
                raise PackageBuildError("File and directory path conflict")

    data = build_zip(files)

    if len(data) > MAX_PACKAGE_BYTES:
        raise PackageBuildError("ZIP exceeds size limit")

    return BuiltPackage(
        data=data,
        checksum=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        file_count=len(files),
    )

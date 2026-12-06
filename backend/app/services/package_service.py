"""BE-10: Build, upload and persist compiled packages."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import CompilationPackage
from backend.app.services.package_builder import build_package
from backend.app.services.package_storage import PackageStorage


def persist_package(
    db: Session,
    compilation_id: UUID,
    project_id: UUID,
    files: dict[str, bytes],
    storage: PackageStorage,
) -> CompilationPackage:
    """Upload a compiled package and persist its metadata."""

    package = build_package(files)

    object_key = (
        f"{project_id}/{compilation_id}/"
        f"{package.checksum}/package.zip"
    )

    existing = db.scalar(
        select(CompilationPackage).where(
            CompilationPackage.compilation_id == compilation_id
        )
    )

    if existing is not None:
        if existing.checksum == package.checksum:
            return existing

        raise ValueError(
            "Compilation already has a different package"
        )

    storage.upload(object_key, package)

    record = CompilationPackage(
        compilation_id=compilation_id,
        object_key=object_key,
        checksum=package.checksum,
        size_bytes=package.size_bytes,
        file_count=package.file_count,
    )

    db.add(record)
    db.flush()

    return record


def get_package(
    db: Session,
    compilation_id: UUID,
) -> CompilationPackage | None:
    return db.scalar(
        select(CompilationPackage).where(
            CompilationPackage.compilation_id == compilation_id
        )
    )

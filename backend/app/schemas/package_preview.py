from uuid import UUID

from pydantic import BaseModel


class PackagePreviewFile(BaseModel):
    path: str
    size_bytes: int
    checksum: str
    content: str | None
    encoding: str | None


class PackagePreviewResponse(BaseModel):
    compilation_id: UUID
    target_platform: str
    checksum: str
    file_count: int
    files: list[PackagePreviewFile]


class InstallationResponse(BaseModel):
    compilation_id: UUID
    target_platform: str
    destination_path: str | None
    steps: list[str]
    command: str | None = None

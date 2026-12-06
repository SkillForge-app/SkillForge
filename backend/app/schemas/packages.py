"""BE-10: Package download response schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class PackageDownloadResponse(BaseModel):
    package_id: UUID
    compilation_id: UUID
    download_url: str
    checksum: str
    size_bytes: int
    file_count: int
    expires_in: int
    expires_at: datetime

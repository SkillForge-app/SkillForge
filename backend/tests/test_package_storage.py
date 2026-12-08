from unittest.mock import Mock

import pytest

from backend.app.core.config import settings
from backend.app.services.package_builder import build_package
from backend.app.services.package_storage import (
    BUCKET_PACKAGES,
    DOWNLOAD_TTL_SECONDS,
    PackageStorage,
)


def test_upload_package():
    client = Mock()
    storage = PackageStorage(client)
    package = build_package({"AGENTS.md": b"Instructions"})
    key = "example/1/package.zip"

    storage.upload(key, package)

    client.put_object.assert_called_once_with(
        Bucket=BUCKET_PACKAGES,
        Key=key,
        Body=package.data,
        ContentType="application/zip",
        Metadata={
            "sha256": package.checksum,
            "file-count": str(package.file_count),
        },
    )


def test_presigned_download_url():
    client = Mock()
    client.generate_presigned_url.return_value = (
        "https://storage.example.com/package.zip?signature=test"
    )

    storage = PackageStorage(client)
    key = "example/1/package.zip"

    url = storage.download_url(key)

    assert url == client.generate_presigned_url.return_value

    client.generate_presigned_url.assert_called_once_with(
        "get_object",
        Params={
            "Bucket": BUCKET_PACKAGES,
            "Key": key,
        },
        ExpiresIn=DOWNLOAD_TTL_SECONDS,
        HttpMethod="GET",
    )


@pytest.mark.parametrize("ttl", [0, -1, 901])
def test_invalid_expiration(ttl):
    client = Mock()
    storage = PackageStorage(client)

    with pytest.raises(ValueError):
        storage.download_url("example/1/package.zip", ttl)

    client.generate_presigned_url.assert_not_called()


def test_missing_storage_configuration(monkeypatch):
    for name in (
        "S3_ENDPOINT",
        "S3_ACCESS_KEY",
        "S3_SECRET_KEY",
    ):
        monkeypatch.setattr(settings, name, "")

    with pytest.raises(RuntimeError):
        PackageStorage.from_env()


def test_upload_failure_propagates():
    client = Mock()
    client.put_object.side_effect = ConnectionError("Storage unavailable")

    storage = PackageStorage(client)
    package = build_package({"AGENTS.md": b"Instructions"})

    with pytest.raises(ConnectionError):
        storage.upload("example/1/package.zip", package)


def test_separate_signing_client():
    upload_client = Mock()
    signing_client = Mock()

    signing_client.generate_presigned_url.return_value = (
        "https://storage.example.com/package.zip?signature=test"
    )

    storage = PackageStorage(upload_client, signing_client)
    package = build_package({"AGENTS.md": b"Instructions"})

    storage.upload("example/1/package.zip", package)
    url = storage.download_url("example/1/package.zip")

    upload_client.put_object.assert_called_once()
    upload_client.generate_presigned_url.assert_not_called()
    signing_client.generate_presigned_url.assert_called_once()

    assert url == signing_client.generate_presigned_url.return_value

import pytest

from backend.app.core.config import settings


@pytest.fixture
def valid_storage(monkeypatch):
    values = {
        "PACKAGE_STORAGE_ENABLED": True,
        "S3_ENDPOINT": "http://localhost:9000",
        "S3_ACCESS_KEY": "test-access",
        "S3_SECRET_KEY": "test-secret",
        "S3_REGION": "us-east-1",
        "S3_PUBLIC_ENDPOINT": "",
    }

    for name, value in values.items():
        monkeypatch.setattr(settings, name, value)

    return settings


def test_valid_storage_settings(valid_storage):
    valid_storage.validate_storage_settings()


def test_storage_disabled(monkeypatch):
    monkeypatch.setattr(settings, "PACKAGE_STORAGE_ENABLED", False)
    monkeypatch.setattr(settings, "S3_ENDPOINT", "")
    settings.validate_storage_settings()


@pytest.mark.parametrize(
    "name",
    [
        "S3_ENDPOINT",
        "S3_ACCESS_KEY",
        "S3_SECRET_KEY",
        "S3_REGION",
    ],
)
def test_required_storage_settings(
    valid_storage, monkeypatch, name
):
    monkeypatch.setattr(valid_storage, name, "")

    with pytest.raises(ValueError, match=name):
        valid_storage.validate_storage_settings()


@pytest.mark.parametrize(
    "endpoint",
    [
        "ftp://storage.example.com",
        "invalid-url",
        "http://",
        "https://user:password@storage.example.com",
        "https://storage.example.com/path",
        "https://storage.example.com?token=test",
        "https://storage.example.com#fragment",
        "https://storage.example.com:99999",
    ],
)
def test_invalid_storage_endpoint(
    valid_storage, monkeypatch, endpoint
):
    monkeypatch.setattr(valid_storage, "S3_ENDPOINT", endpoint)

    with pytest.raises(ValueError, match="Invalid S3_ENDPOINT"):
        valid_storage.validate_storage_settings()


def test_valid_public_endpoint(valid_storage, monkeypatch):
    monkeypatch.setattr(
        valid_storage,
        "S3_PUBLIC_ENDPOINT",
        "https://storage.example.com",
    )

    valid_storage.validate_storage_settings()


def test_invalid_public_endpoint(valid_storage, monkeypatch):
    monkeypatch.setattr(
        valid_storage,
        "S3_PUBLIC_ENDPOINT",
        "ftp://storage.example.com",
    )

    with pytest.raises(ValueError, match="Invalid S3_PUBLIC_ENDPOINT"):
        valid_storage.validate_storage_settings()


def test_production_rejects_http_public_endpoint(
    valid_storage, monkeypatch
):
    monkeypatch.setattr(valid_storage, "APP_ENV", "production")
    monkeypatch.setattr(
        valid_storage,
        "S3_PUBLIC_ENDPOINT",
        "http://storage.example.com",
    )

    with pytest.raises(ValueError, match="requires HTTPS"):
        valid_storage.validate_storage_settings()


def test_production_accepts_https_public_endpoint(
    valid_storage, monkeypatch
):
    monkeypatch.setattr(valid_storage, "APP_ENV", "production")
    monkeypatch.setattr(
        valid_storage,
        "S3_PUBLIC_ENDPOINT",
        "https://storage.example.com",
    )

    valid_storage.validate_storage_settings()


def test_production_rejects_http_download_fallback(
    valid_storage, monkeypatch
):
    monkeypatch.setattr(valid_storage, "APP_ENV", "production")
    monkeypatch.setattr(valid_storage, "S3_PUBLIC_ENDPOINT", "")

    with pytest.raises(ValueError, match="requires HTTPS"):
        valid_storage.validate_storage_settings()

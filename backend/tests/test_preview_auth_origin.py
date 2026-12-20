import pytest
from fastapi import HTTPException, Request

from backend.app.api.routes.auth import require_browser_origin
from backend.app.core.config import settings


PREVIEW_REGEX = (
    r"^https://pr-[0-9]+-skillforge-web-preview"
    r"\.trusted-example\.workers\.dev$"
)

PREVIEW_ORIGIN = (
    "https://pr-123-skillforge-web-preview"
    ".trusted-example.workers.dev"
)

PUBLIC_ORIGIN = "https://staging.example.com"


def make_request(*origins: str) -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/auth/browser/login",
            "headers": [
                (b"origin", origin.encode("ascii"))
                for origin in origins
            ],
        }
    )


@pytest.fixture(autouse=True)
def configure_origin_settings(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "staging")
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", PUBLIC_ORIGIN)
    monkeypatch.setattr(
        settings, "PREVIEW_ALLOWED_ORIGIN_REGEX", PREVIEW_REGEX
    )


@pytest.mark.parametrize(
    "origin",
    [PUBLIC_ORIGIN, PREVIEW_ORIGIN],
)
def test_allowed_staging_origin(origin):
    require_browser_origin(make_request(origin))


@pytest.mark.parametrize(
    "environment",
    ["production", "development", "test"],
)
def test_preview_rejected_outside_staging(monkeypatch, environment):
    monkeypatch.setattr(settings, "APP_ENV", environment)

    with pytest.raises(HTTPException) as exc:
        require_browser_origin(make_request(PREVIEW_ORIGIN))

    assert exc.value.status_code == 403


@pytest.mark.parametrize(
    "environment",
    ["production", "development", "test", "staging"],
)
def test_public_origin_remains_allowed(monkeypatch, environment):
    monkeypatch.setattr(settings, "APP_ENV", environment)
    require_browser_origin(make_request(PUBLIC_ORIGIN))


@pytest.mark.parametrize(
    "origin",
    [
        "null",
        "",
        "https://evil.example.com",
        "https://pr-123-skillforge-web-preview.evil.workers.dev",
        PREVIEW_ORIGIN + ".evil.example.com",
        PREVIEW_ORIGIN + "/",
        PREVIEW_ORIGIN + "/login",
        PREVIEW_ORIGIN + "?query=1",
        PREVIEW_ORIGIN + "#fragment",
        PREVIEW_ORIGIN + ":443",
        PREVIEW_ORIGIN + ":invalid",
        PREVIEW_ORIGIN.replace("https://", "http://"),
        PREVIEW_ORIGIN.replace("https://", "https://user@"),
        PREVIEW_ORIGIN.replace("pr-123", "pr-abc"),
        PREVIEW_ORIGIN + " ",
        PREVIEW_ORIGIN + ", https://evil.example.com",
    ],
)
def test_untrusted_origin_rejected(origin):
    with pytest.raises(HTTPException) as exc:
        require_browser_origin(make_request(origin))

    assert exc.value.status_code == 403


def test_missing_origin_rejected():
    with pytest.raises(HTTPException) as exc:
        require_browser_origin(make_request())

    assert exc.value.status_code == 403


def test_duplicate_origin_rejected():
    with pytest.raises(HTTPException) as exc:
        require_browser_origin(
            make_request(PUBLIC_ORIGIN, PREVIEW_ORIGIN)
        )

    assert exc.value.status_code == 403


@pytest.mark.parametrize("pattern", ["", "["])
def test_disabled_or_invalid_regex_rejected(monkeypatch, pattern):
    monkeypatch.setattr(
        settings, "PREVIEW_ALLOWED_ORIGIN_REGEX", pattern
    )

    with pytest.raises(HTTPException) as exc:
        require_browser_origin(make_request(PREVIEW_ORIGIN))

    assert exc.value.status_code == 403

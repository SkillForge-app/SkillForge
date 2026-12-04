import pytest

from backend.app.services.oauth_service import (
    OAuthIdentityError,
    parse_google_user,
    parse_github_user,
)


def test_google_verified_user():
    user = parse_google_user({
        "sub": "12345",
        "email": "test@example.com",
        "email_verified": True,
        "name": "Test User",
    })

    assert user.provider == "google"
    assert user.provider_user_id == "12345"
    assert user.email == "test@example.com"
    assert user.email_verified is True


def test_google_unverified_email():
    with pytest.raises(OAuthIdentityError):
        parse_google_user({
            "sub": "12345",
            "email": "test@example.com",
            "email_verified": False,
        })


def test_google_missing_email():
    with pytest.raises(OAuthIdentityError):
        parse_google_user({
            "sub": "12345",
            "email_verified": True,
        })


def test_google_missing_user_id():
    with pytest.raises(OAuthIdentityError):
        parse_google_user({
            "email": "test@example.com",
            "email_verified": True,
        })


def test_github_verified_user():
    user = parse_github_user(
        {"id": 12345, "login": "testuser"},
        [{
            "email": "test@example.com",
            "primary": True,
            "verified": True,
        }],
    )

    assert user.provider == "github"
    assert user.provider_user_id == "12345"
    assert user.email_verified is True
    assert user.full_name == "testuser"


def test_github_unverified_email():
    with pytest.raises(OAuthIdentityError):
        parse_github_user(
            {"id": 12345},
            [{
                "email": "test@example.com",
                "primary": True,
                "verified": False,
            }],
        )


def test_github_missing_email():
    with pytest.raises(OAuthIdentityError):
        parse_github_user(
            {"id": 12345},
            [],
        )


def test_github_missing_user_id():
    with pytest.raises(OAuthIdentityError):
        parse_github_user(
            {},
            [{
                "email": "test@example.com",
                "primary": True,
                "verified": True,
            }],
        )


def test_github_non_primary_email():
    with pytest.raises(OAuthIdentityError):
        parse_github_user(
            {"id": 12345},
            [{
                "email": "test@example.com",
                "primary": False,
                "verified": True,
            }],
        )


def test_github_selects_verified_primary_email():
    user = parse_github_user(
        {"id": 12345},
        [
            {
                "email": "other@example.com",
                "primary": False,
                "verified": True,
            },
            {
                "email": "main@example.com",
                "primary": True,
                "verified": True,
            },
        ],
    )

    assert user.email == "main@example.com"
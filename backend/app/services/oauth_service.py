from typing import Any, Mapping

from backend.app.schemas.auth import OAuthUserInfo


class OAuthIdentityError(Exception):
    pass


def parse_google_user(
    profile: Mapping[str, Any],
) -> OAuthUserInfo:

    user_id = profile.get("sub")
    email = profile.get("email")

    if not user_id or not email:
        raise OAuthIdentityError(
            "Google account information is incomplete"
        )

    if profile.get("email_verified") is not True:
        raise OAuthIdentityError(
            "Google email is not verified"
        )

    return OAuthUserInfo(
        provider="google",
        provider_user_id=str(user_id),
        email=email,
        email_verified=True,
        full_name=profile.get("name"),
    )


def parse_github_user(
    profile: Mapping[str, Any],
    emails: list[dict[str, Any]],
) -> OAuthUserInfo:

    user_id = profile.get("id")

    if not user_id:
        raise OAuthIdentityError(
            "GitHub account ID is missing"
        )

    verified_email = next(
        (
            item.get("email")
            for item in emails
            if item.get("primary") is True
            and item.get("verified") is True
            and item.get("email")
        ),
        None,
    )

    if not verified_email:
        raise OAuthIdentityError(
            "GitHub verified primary email is missing"
        )

    return OAuthUserInfo(
        provider="github",
        provider_user_id=str(user_id),
        email=verified_email,
        email_verified=True,
        full_name=profile.get("name") or profile.get("login"),
    )
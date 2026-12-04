from authlib.integrations.base_client import OAuthError
from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError
from starlette.responses import Response

from backend.app.core.config import settings
from backend.app.core.oauth import oauth, is_provider_configured
from backend.app.schemas.auth import OAuthProvider, OAuthUserInfo
from backend.app.services.oauth_service import (
    OAuthIdentityError,
    parse_google_user,
    parse_github_user,
)


router = APIRouter(
    prefix="/api/v1/auth",
    tags=["Authentication"],
)


@router.get("/{provider}/login")
async def oauth_login(
    provider: OAuthProvider,
    request: Request,
) -> Response:

    if not is_provider_configured(provider):
        raise HTTPException(
            status_code=503,
            detail=f"{provider} OAuth is not configured",
        )

    if not settings.SESSION_SECRET_KEY:
        raise HTTPException(
            status_code=503,
            detail="OAuth session is not configured",
        )

    client = oauth.create_client(provider)

    if client is None:
        raise HTTPException(
            status_code=503,
            detail="OAuth provider is unavailable",
        )

    redirect_uri = request.url_for(
        "oauth_callback",
        provider=provider,
    )

    response: Response = await client.authorize_redirect(
        request,
        str(redirect_uri),
    )

    return response


async def get_oauth_identity(
    provider: OAuthProvider,
    request: Request,
) -> OAuthUserInfo:

    if not is_provider_configured(provider):
        raise HTTPException(
            status_code=503,
            detail=f"{provider} OAuth is not configured",
        )

    if not settings.SESSION_SECRET_KEY:
        raise HTTPException(
            status_code=503,
            detail="OAuth session is not configured",
        )

    client = oauth.create_client(provider)

    if client is None:
        raise HTTPException(
            status_code=503,
            detail="OAuth provider is unavailable",
        )

    try:
        token = await client.authorize_access_token(request)

        if provider == "google":
            profile = token.get("userinfo")

            if not profile:
                raise OAuthIdentityError(
                    "Verified Google identity is missing"
                )

            return parse_google_user(profile)

        profile_response = await client.get(
            "user",
            token=token,
        )

        emails_response = await client.get(
            "user/emails",
            token=token,
        )

        if (
            profile_response.status_code != 200
            or emails_response.status_code != 200
        ):
            raise HTTPException(
                status_code=502,
                detail="Failed to retrieve OAuth identity",
            )

        return parse_github_user(
            profile_response.json(),
            emails_response.json(),
        )

    except OAuthError as exc:
        raise HTTPException(
            status_code=401,
            detail="OAuth authentication failed",
        ) from exc

    except (OAuthIdentityError, ValidationError) as exc:
        raise HTTPException(
            status_code=401,
            detail="OAuth identity verification failed",
        ) from exc


@router.get("/{provider}/callback")
async def oauth_callback(
    provider: OAuthProvider,
    request: Request,
) -> Response:

    await get_oauth_identity(provider, request)

    raise HTTPException(
        status_code=501,
        detail="OAuth account integration is pending",
    )
from urllib.parse import urlsplit

from fastapi import Depends
from sqlalchemy.orm import Session

from backend.app.core.auth_dependencies import (
    get_current_user,
    require_admin,
)
from backend.app.db.models import User
from backend.app.db.session import get_db
from backend.app.schemas.auth import (
    AuthResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)
from backend.app.services.auth_service import (
    login_user,
    oauth_user,
    register_user,
)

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

    base_url = settings.PUBLIC_BASE_URL.rstrip("/")

    try:
        parsed = urlsplit(base_url)
        valid_base_url = (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not parsed.query
            and not parsed.fragment
            and not parsed.path
            and (
                parsed.scheme == "https"
                or (
                    settings.DEBUG
                    and parsed.hostname in {"localhost", "127.0.0.1"}
                )
            )
        )

        # Validate malformed port values.
        _ = parsed.port

    except ValueError:
        valid_base_url = False

    if not valid_base_url:
        raise HTTPException(
            status_code=503,
            detail="OAuth public URL is not configured",
        )

    redirect_uri = (
        f"{base_url}/api/v1/auth/{provider}/callback"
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



@router.get("/{provider}/callback", response_model=AuthResponse)
async def oauth_callback(
    provider: OAuthProvider,
    request: Request,
    db: Session = Depends(get_db),
) -> AuthResponse:
    identity = await get_oauth_identity(provider, request)

    if identity.provider != provider:
        raise HTTPException(status_code=401, detail="Invalid OAuth provider")

    return oauth_user(db, identity)


@router.post("/register", response_model=AuthResponse, status_code=201)
def register(
    payload: UserRegisterRequest,
    db: Session = Depends(get_db),
) -> AuthResponse:
    return register_user(db, payload)


@router.post("/login", response_model=AuthResponse)
def login(
    payload: UserLoginRequest,
    db: Session = Depends(get_db),
) -> AuthResponse:
    return login_user(db, payload)


@router.get("/me", response_model=UserResponse)
def me(
    user: User = Depends(get_current_user),
) -> UserResponse:
    return UserResponse.model_validate(user)


@router.get("/admin/check", response_model=UserResponse)
def admin_check(
    user: User = Depends(require_admin),
) -> UserResponse:
    return UserResponse.model_validate(user)

import logging
import re
from typing import Any

from redis.exceptions import RedisError

from backend.app.api.coded_errors import CodedHTTPException
from backend.app.core.auth_redirect import safe_return_to
from backend.app.core.browser_session import COOKIE_NAME, revoke_session
from backend.app.core.security import verify_password
from backend.app.schemas.common import CodedErrorResponse
from backend.app.services.account_deletion import delete_account
from backend.app.services.auth_rate_limit import (
    enforce_account_delete,
    enforce_login,
    enforce_register,
)
from backend.app.services.storage_purge import purge_storage
from backend.app.core.session_dependencies import (
    issue_browser_session,
    load_browser_session,
    logout_browser_session,
)
from backend.app.queues import redis_connection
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
    AccountDeleteRequest,
    AuthResponse,
    BrowserAuthResponse,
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
from starlette.responses import RedirectResponse, Response

from backend.app.core.config import settings
from backend.app.core.oauth import oauth, is_provider_configured
from backend.app.schemas.auth import OAuthProvider, OAuthUserInfo
from backend.app.services.oauth_service import (
    OAuthIdentityError,
    parse_google_user,
    parse_github_user,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/auth",
    tags=["Authentication"],
)


@router.get("/{provider}/login")
async def oauth_login(
    provider: OAuthProvider,
    request: Request,
    browser: bool = False,
    return_to: str | None = None,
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

    if browser:
        from urllib.parse import parse_qs

        location = response.headers.get("location", "")
        state = parse_qs(urlsplit(location).query).get("state", [])

        if len(state) != 1 or not state[0]:
            raise HTTPException(
                status_code=503,
                detail="OAuth state unavailable",
            )

        request.session["browser_oauth"] = {
            "provider": provider,
            "state": state[0],
            "return_to": safe_return_to(return_to),
        }
    elif "session" in request.scope:
        request.session.pop("browser_oauth", None)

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
) -> AuthResponse | Response:
    identity = await get_oauth_identity(provider, request)

    if identity.provider != provider:
        raise HTTPException(status_code=401, detail="Invalid OAuth provider")

    result = oauth_user(db, identity)

    flow = (
        request.session.pop("browser_oauth", None)
        if "session" in request.scope
        else None
    )

    if (
        isinstance(flow, dict)
        and flow.get("provider") == provider
        and flow.get("state")
        and flow.get("state") == request.query_params.get("state")
    ):
        response = RedirectResponse(
            safe_return_to(flow.get("return_to")),
            status_code=303,
        )
        issue_browser_session(
            request,
            response,
            redis_connection,
            result.user.id,
            secure=not browser_local_http(),
        )
        return response

    return result


# P1-1: 429 (rate_limited, Retry-After) and 503 (auth_limiter_unavailable).
RATE_LIMIT_RESPONSES: dict[int | str, dict[str, Any]] = {
    429: {
        "model": CodedErrorResponse,
        "description": "error_code rate_limited; wait Retry-After seconds",
    },
    503: {
        "model": CodedErrorResponse,
        "description": "error_code auth_limiter_unavailable: the limit service is down",
    },
}


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=201,
    responses=RATE_LIMIT_RESPONSES,
)
def register(
    payload: UserRegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AuthResponse:
    enforce_register(request, payload.email)
    return register_user(db, payload)


@router.post(
    "/login",
    response_model=AuthResponse,
    responses=RATE_LIMIT_RESPONSES,
)
def login(
    payload: UserLoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AuthResponse:
    enforce_login(request, payload.email)
    return login_user(db, payload)


@router.get("/me", response_model=UserResponse)
def me(
    user: User = Depends(get_current_user),
) -> UserResponse:
    return UserResponse.model_validate(user)


@router.delete(
    "/me",
    status_code=204,
    responses={
        403: {
            "model": CodedErrorResponse,
            "description": (
                "error_code password_incorrect (accounts with a password) or "
                "confirmation_mismatch (GitHub or Google only: confirm_email "
                "is not the account's email); or an invalid request origin"
            ),
        },
        409: {
            "model": CodedErrorResponse,
            "description": (
                "error_code project_busy (a project has work queued or "
                "running) or last_admin"
            ),
        },
        429: {
            "model": CodedErrorResponse,
            "description": "error_code rate_limited; wait Retry-After seconds",
        },
        503: {
            "model": CodedErrorResponse,
            "description": "error_code auth_limiter_unavailable",
        },
    },
)
def delete_me(
    payload: AccountDeleteRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """P2-6: delete the account and everything it owns.

    Projects go with their design runs (and request text), spec versions,
    compilations, packages and evaluation runs; skill requests, ratings and
    sign-in identities go too. Published skills stay in the registry with the
    owner detached (author_deleted). Confirm with `password`, or with
    `confirm_email` for an account that has no password.
    """
    cookie_session = request.headers.get("Authorization") is None

    if cookie_session:
        require_browser_origin(request)

    enforce_account_delete(user.id)

    user_id = user.id

    if user.password_hash:
        if payload.password is None or not verify_password(
            payload.password, user.password_hash
        ):
            raise CodedHTTPException(
                status_code=403,
                detail="Password is incorrect",
                error_code="password_incorrect",
            )
    elif (
        payload.confirm_email is None
        or payload.confirm_email.strip().lower() != user.email.strip().lower()
    ):
        raise CodedHTTPException(
            status_code=403,
            detail="Confirmation email does not match the account",
            error_code="confirmation_mismatch",
        )

    try:
        deletion = delete_account(db, user_id)
        db.commit()
    except Exception:
        db.rollback()
        raise

    logger.info(
        "Account deleted: user_id=%s counts=%s",
        user_id,
        deletion.counts,
    )

    purge_storage(db, deletion.storage_ids)

    response = Response(status_code=204)
    response.headers["Cache-Control"] = "no-store"

    if cookie_session:
        # The session dies anyway (no user behind it); revoking it is tidy,
        # not required, so a Redis error here does not turn 204 into 503.
        try:
            revoke_session(redis_connection, request.cookies.get(COOKIE_NAME))
        except RedisError:
            logger.warning("Session revoke after account delete failed")

        response.delete_cookie(
            key=COOKIE_NAME,
            path="/",
            secure=not browser_local_http(),
            httponly=True,
            samesite="lax",
        )

    return response


@router.get("/admin/check", response_model=UserResponse)
def admin_check(
    user: User = Depends(require_admin),
) -> UserResponse:
    return UserResponse.model_validate(user)


def require_browser_origin(request: Request) -> None:
    expected = settings.PUBLIC_BASE_URL.rstrip("/")
    origins = request.headers.getlist("Origin")
    origin = origins[0] if len(origins) == 1 else None

    if expected and origin == expected:
        return

    if (
        settings.APP_ENV == "staging"
        and settings.PREVIEW_ALLOWED_ORIGIN_REGEX
        and origin
        and len(origin) <= 512
        and not any(char.isspace() for char in origin)
    ):
        try:
            parsed = urlsplit(origin)
            if (
                parsed.scheme == "https"
                and parsed.hostname
                and parsed.username is None
                and parsed.password is None
                and parsed.port is None
                and origin == f"https://{parsed.hostname}"
                and re.fullmatch(
                    settings.PREVIEW_ALLOWED_ORIGIN_REGEX,
                    origin,
                )
            ):
                return
        except (ValueError, re.error):
            pass

    raise HTTPException(
        status_code=403,
        detail="Invalid request origin",
    )


def browser_auth_response(
    request: Request,
    response: Response,
    result: AuthResponse,
    return_to: str | None,
) -> BrowserAuthResponse:
    session = issue_browser_session(
        request,
        response,
        redis_connection,
        result.user.id,
        secure=not browser_local_http(),
    )

    return BrowserAuthResponse(
        user=result.user,
        csrf_token=session.csrf_token,
        expires_in=session.expires_in,
        return_to=safe_return_to(return_to),
    )


@router.post(
    "/browser/register",
    response_model=BrowserAuthResponse,
    status_code=201,
    responses=RATE_LIMIT_RESPONSES,
)
def browser_register(
    payload: UserRegisterRequest,
    request: Request,
    response: Response,
    return_to: str | None = None,
    db: Session = Depends(get_db),
) -> BrowserAuthResponse:
    require_browser_origin(request)
    enforce_register(request, payload.email)

    return browser_auth_response(
        request,
        response,
        register_user(db, payload),
        return_to,
    )


@router.post(
    "/browser/login",
    response_model=BrowserAuthResponse,
    responses=RATE_LIMIT_RESPONSES,
)
def browser_login(
    payload: UserLoginRequest,
    request: Request,
    response: Response,
    return_to: str | None = None,
    db: Session = Depends(get_db),
) -> BrowserAuthResponse:
    require_browser_origin(request)
    enforce_login(request, payload.email)

    return browser_auth_response(
        request,
        response,
        login_user(db, payload),
        return_to,
    )


@router.get(
    "/session",
    response_model=BrowserAuthResponse,
)
def browser_session(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> BrowserAuthResponse:
    session = load_browser_session(request, redis_connection)
    user = db.get(User, session.user_id)

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=401,
            detail="Account unavailable",
        )

    response.headers["Cache-Control"] = "no-store"

    return BrowserAuthResponse(
        user=UserResponse.model_validate(user),
        csrf_token=session.csrf_token,
        expires_in=session.expires_in,
    )


@router.post("/logout", status_code=204)
def browser_logout(
    request: Request,
) -> Response:
    require_browser_origin(request)
    response = Response(status_code=204)

    logout_browser_session(
        request,
        response,
        redis_connection,
        secure=not browser_local_http(),
    )

    return response


def browser_local_http() -> bool:
    parsed = urlsplit(settings.PUBLIC_BASE_URL)
    return (
        settings.DEBUG
        and parsed.scheme == "http"
        and parsed.hostname in {"localhost", "127.0.0.1"}
    )

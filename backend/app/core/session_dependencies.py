"""Browser session authentication and CSRF protection."""

from fastapi import HTTPException, Request, Response
from redis import Redis
from redis.exceptions import RedisError

from backend.app.core.browser_session import (
    COOKIE_NAME,
    SESSION_TTL,
    BrowserSession,
    create_session,
    read_session,
    revoke_session,
    valid_csrf,
)
from uuid import UUID


def load_browser_session(
    request: Request,
    redis: Redis,
) -> BrowserSession:
    try:
        session = read_session(
            redis, request.cookies.get(COOKIE_NAME)
        )
    except RedisError as exc:
        raise HTTPException(
            status_code=503,
            detail="Session service unavailable",
        ) from exc

    if session is None:
        raise HTTPException(
            status_code=401,
            detail="Session expired or invalid",
        )

    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        if not valid_csrf(
            session, request.headers.get("X-CSRF-Token")
        ):
            raise HTTPException(
                status_code=403,
                detail="Invalid CSRF token",
            )

    return session


def issue_browser_session(
    request: Request,
    response: Response,
    redis: Redis,
    user_id: UUID,
    *,
    secure: bool = True,
) -> BrowserSession:
    try:
        revoke_session(
            redis, request.cookies.get(COOKIE_NAME)
        )
        token, session = create_session(redis, user_id)
    except RedisError as exc:
        raise HTTPException(
            status_code=503,
            detail="Session service unavailable",
        ) from exc

    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )

    response.headers["Cache-Control"] = "no-store"

    return session


def logout_browser_session(
    request: Request,
    response: Response,
    redis: Redis,
    *,
    secure: bool = True,
) -> None:
    load_browser_session(request, redis)

    try:
        revoke_session(
            redis, request.cookies.get(COOKIE_NAME)
        )
    except RedisError as exc:
        raise HTTPException(
            status_code=503,
            detail="Session service unavailable",
        ) from exc

    response.delete_cookie(
        key=COOKIE_NAME,
        path="/",
        secure=secure,
        httponly=True,
        samesite="lax",
    )

    response.headers["Cache-Control"] = "no-store"

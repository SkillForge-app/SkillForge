from uuid import UUID

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.app.core.security import (
    InvalidTokenError,
    decode_access_token,
)
from backend.app.core.session_dependencies import load_browser_session
from backend.app.queues import redis_connection
from backend.app.db.models import User
from backend.app.db.session import get_db

bearer = HTTPBearer(auto_error=False)


def unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Invalid or expired credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if request.headers.get("Authorization") is not None:
        if credentials is None:
            raise unauthorized()

        try:
            payload = decode_access_token(credentials.credentials)
            user_id = UUID(payload["sub"])
        except (InvalidTokenError, ValueError, TypeError, KeyError):
            raise unauthorized()
    else:
        session = load_browser_session(request, redis_connection)
        user_id = session.user_id

    user = db.get(User, user_id)

    if user is None or not user.is_active:
        raise unauthorized()

    return user


def require_admin(
    user: User = Depends(get_current_user),
) -> User:
    if user.role != "admin":
        raise HTTPException(
            status_code=403,
            detail="Admin access required",
        )
    return user

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.core.security import (
    create_access_token,
    hash_password,
    verify_password,
)
from backend.app.db.models import OAuthIdentity, User
from backend.app.schemas.auth import (
    AuthResponse,
    OAuthUserInfo,
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)


def find_user(db: Session, email: str) -> User | None:
    return db.scalar(
        select(User).where(
            func.lower(User.email) == email.strip().lower()
        )
    )


def auth_response(user: User) -> AuthResponse:
    return AuthResponse(
        user=UserResponse.model_validate(user),
        token=TokenResponse(
            access_token=create_access_token(user.id),
            expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        ),
    )


def save_user(db: Session, user: User) -> AuthResponse:
    try:
        db.flush()
        db.refresh(user)
        result = auth_response(user)
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Account already exists",
        )


def register_user(
    db: Session, payload: UserRegisterRequest
) -> AuthResponse:
    email = str(payload.email).strip().lower()
    name = payload.full_name.strip()

    if len(name) < 2:
        raise HTTPException(status_code=422, detail="Invalid full name")

    if find_user(db, email) is not None:
        raise HTTPException(status_code=409, detail="Account already exists")

    user = User(
        email=email,
        full_name=name,
        password_hash=hash_password(payload.password),
        role="user",
        is_active=True,
    )

    db.add(user)
    return save_user(db, user)


def login_user(
    db: Session, payload: UserLoginRequest
) -> AuthResponse:
    user = find_user(db, str(payload.email))

    if (
        user is None
        or not user.is_active
        or not user.password_hash
        or not verify_password(payload.password, user.password_hash)
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
        )

    return auth_response(user)


def oauth_user(
    db: Session, identity: OAuthUserInfo
) -> AuthResponse:
    if not identity.email_verified:
        raise HTTPException(status_code=401, detail="Email not verified")

    if len(identity.provider_user_id) > 255:
        raise HTTPException(status_code=422, detail="Invalid OAuth identity")

    linked = db.scalar(
        select(OAuthIdentity).where(
            OAuthIdentity.provider == identity.provider,
            OAuthIdentity.provider_user_id == identity.provider_user_id,
        )
    )

    if linked is not None:
        user = db.get(User, linked.user_id)

        if user is None or not user.is_active:
            raise HTTPException(status_code=401, detail="Account unavailable")

        return auth_response(user)

    email = str(identity.email).strip().lower()

    if find_user(db, email) is not None:
        raise HTTPException(
            status_code=409,
            detail="Account exists; explicit account linking required",
        )

    user = User(
        email=email,
        full_name=(identity.full_name or "User").strip()[:100] or "User",
        password_hash=None,
        role="user",
        is_active=True,
    )

    try:
        db.add(user)
        db.flush()

        db.add(OAuthIdentity(
            user_id=user.id,
            provider=identity.provider,
            provider_user_id=identity.provider_user_id,
        ))

        return save_user(db, user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Account already exists")

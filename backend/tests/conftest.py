from secrets import token_urlsafe
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.core.security import create_access_token
from backend.app.db.models import User


@pytest.fixture
def auth_headers_factory(monkeypatch):
    monkeypatch.setattr(
        settings,
        "JWT_SECRET_KEY",
        token_urlsafe(48),
    )

    def create_headers(
        db: Session,
        role: str = "user",
        is_active: bool = True,
    ) -> dict[str, str]:
        user = User(
            email=f"{uuid4()}@example.com",
            full_name="BE17 Test User",
            password_hash=None,
            role=role,
            is_active=is_active,
        )

        db.add(user)
        db.flush()

        return {
            "Authorization": (
                f"Bearer {create_access_token(user.id)}"
            )
        }

    return create_headers

from unittest.mock import MagicMock

import pytest

from backend.app.admin import AdminBootstrapError, create_admin
from backend.app.core.security import verify_password
from backend.app.schemas.auth import UserRegisterRequest


def payload() -> UserRegisterRequest:
    return UserRegisterRequest(
        email="admin@example.com",
        full_name="Test Administrator",
        password="Test-Admin-Password-2026!",
    )


def test_create_first_admin() -> None:
    db = MagicMock()
    db.scalar.side_effect = [None, None]

    create_admin(db, payload())

    user = db.add.call_args.args[0]

    assert user.email == "admin@example.com"
    assert user.role == "admin"
    assert user.is_active is True
    assert user.password_hash != payload().password
    assert verify_password(
        payload().password,
        user.password_hash,
    )

    db.execute.assert_called_once()
    db.commit.assert_called_once()


def test_reject_second_admin() -> None:
    db = MagicMock()
    db.scalar.return_value = "existing-admin"

    with pytest.raises(
        AdminBootstrapError,
        match="administrator already exists",
    ):
        create_admin(db, payload())

    db.add.assert_not_called()
    db.commit.assert_not_called()
    db.rollback.assert_called_once()


def test_reject_existing_account() -> None:
    db = MagicMock()
    db.scalar.side_effect = [None, object()]

    with pytest.raises(
        AdminBootstrapError,
        match="Account already exists",
    ):
        create_admin(db, payload())

    db.add.assert_not_called()
    db.commit.assert_not_called()
    db.rollback.assert_called_once()


def test_rollback_on_database_failure() -> None:
    db = MagicMock()
    db.scalar.side_effect = [None, None]
    db.commit.side_effect = RuntimeError("Database failure")

    with pytest.raises(RuntimeError):
        create_admin(db, payload())

    db.rollback.assert_called_once()

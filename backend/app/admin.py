"""Management command for bootstrapping the first administrator."""

import argparse
import sys
from getpass import getpass

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.core.security import hash_password
from backend.app.db.models import User
from backend.app.schemas.auth import UserRegisterRequest
from backend.app.services.auth_service import find_user


class AdminBootstrapError(Exception):
    pass


def create_admin(
    db: Session,
    payload: UserRegisterRequest,
) -> None:
    email = str(payload.email).strip().lower()
    name = payload.full_name.strip()

    if len(name) < 2:
        raise AdminBootstrapError("Invalid full name")

    try:
        db.execute(
            text("SELECT pg_advisory_xact_lock(742019004)")
        )

        existing_admin = db.scalar(
            select(User.id).where(
                User.role == "admin"
            ).limit(1)
        )

        if existing_admin is not None:
            raise AdminBootstrapError(
                "An administrator already exists"
            )

        if find_user(db, email) is not None:
            raise AdminBootstrapError(
                "Account already exists; automatic promotion is disabled"
            )

        db.add(User(
            email=email,
            full_name=name,
            password_hash=hash_password(payload.password),
            role="admin",
            is_active=True,
        ))

        db.commit()

    except Exception:
        db.rollback()
        raise


def main() -> int:
    parser = argparse.ArgumentParser(
        description="SkillForge administrator management"
    )

    parser.add_argument("command", choices=["create"])
    parser.add_argument("--email", required=True)
    parser.add_argument("--full-name", required=True)

    args = parser.parse_args()

    if not sys.stdin.isatty():
        print("Interactive terminal required", file=sys.stderr)
        return 1

    try:
        password = getpass("Admin password: ")
        confirmation = getpass("Confirm password: ")

        if password != confirmation:
            print("Passwords do not match", file=sys.stderr)
            return 1

        payload = UserRegisterRequest(
            email=args.email,
            full_name=args.full_name,
            password=password,
        )

        from backend.app.db.session import SessionLocal

        with SessionLocal() as db:
            create_admin(db, payload)

    except ValidationError:
        print("Invalid administrator details", file=sys.stderr)
        return 1

    except AdminBootstrapError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    except (SQLAlchemyError, RuntimeError):
        print("Administrator creation failed", file=sys.stderr)
        return 1

    except (KeyboardInterrupt, EOFError):
        print("Administrator creation cancelled", file=sys.stderr)
        return 1

    print("Administrator created successfully")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

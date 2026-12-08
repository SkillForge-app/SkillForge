import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from backend.app.db.session import engine
from backend.app.services.moderation_blocklist import (
    lock_moderation_transaction,
)
from backend.tests.database_guard import is_safe_test_database


pytestmark = pytest.mark.skipif(
    not is_safe_test_database(
        engine.url.render_as_string(hide_password=False)
    ),
    reason="Dedicated test database required",
)


def test_moderation_lock_serializes_transactions():
    with Session(engine) as first, Session(engine) as second:
        lock_moderation_transaction(first)

        second.execute(
            text("SET LOCAL lock_timeout = '500ms'")
        )

        with pytest.raises(DBAPIError) as error:
            lock_moderation_transaction(second)

        assert error.value.orig.sqlstate == "55P03"

        second.rollback()
        first.commit()

        lock_moderation_transaction(second)
        second.commit()


def test_moderation_lock_released_on_rollback():
    with Session(engine) as first, Session(engine) as second:
        lock_moderation_transaction(first)

        first.rollback()

        second.execute(
            text("SET LOCAL lock_timeout = '500ms'")
        )

        lock_moderation_transaction(second)
        second.commit()

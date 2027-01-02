"""P1-8: admin-only lists (users, skills, blocked attempts, takedowns) and the role switch."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text, update
from sqlalchemy.orm import Session

from backend.app.api.coded_errors import CodedHTTPException
from backend.app.db.models import Project, SafetyBlockLog, Skill, User
from backend.app.db.session import engine, get_db
from backend.app.main import app
from backend.app.services import admin as admin_service
from backend.tests.database_guard import is_safe_test_database

pytestmark = pytest.mark.skipif(
    not is_safe_test_database(engine.url.render_as_string(hide_password=False)),
    reason="Dedicated test database required",
)

BASE = "/api/v1/admin"
LISTS = ["/users", "/skills", "/blocked-attempts", "/takedowns"]
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


@pytest.fixture
def setup(auth_headers_factory):
    with engine.connect() as connection:
        transaction = connection.begin()
        db = Session(bind=connection, join_transaction_mode="create_savepoint")

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db

        try:
            with TestClient(app) as client:
                user = auth_headers_factory(db)
                admin = auth_headers_factory(db, role="admin")
                db.commit()
                yield client, db, user, admin, auth_headers_factory
        finally:
            app.dependency_overrides.pop(get_db, None)
            db.close()
            transaction.rollback()


def user_id(headers) -> UUID:
    token = headers["Authorization"].removeprefix("Bearer ")
    # The test only reads the subject of a token it just minted.
    return UUID(jwt.decode(token, options={"verify_signature": False})["sub"])


def get_page(client, headers, path, query=""):
    response = client.get(f"{BASE}{path}{query}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def add_skill(db, owner_id, *, public=True, taken_down=False, at=T0, name=None):
    skill = Skill(
        user_id=owner_id,
        name=name or f"Admin list skill {uuid4()}",
        is_public=public and not taken_down,
        created_at=at,
    )
    if taken_down:
        skill.taken_down_at = at
        skill.taken_down_by = uuid4()
        skill.takedown_reason = "Breaks the content policy"
    db.add(skill)
    db.flush()
    return skill


# --- 401 and 403 ------------------------------------------------------------


@pytest.mark.parametrize("path", LISTS)
def test_lists_need_sign_in(setup, path):
    client, *_ = setup
    assert client.get(f"{BASE}{path}").status_code == 401


@pytest.mark.parametrize("path", LISTS)
def test_lists_are_admin_only(setup, path):
    client, _, user, _, _ = setup
    response = client.get(f"{BASE}{path}", headers=user)
    assert response.status_code == 403
    assert response.json()["detail"] == "Admin access required"


def test_role_switch_needs_sign_in(setup):
    client, _, user, _, _ = setup
    response = client.post(
        f"{BASE}/users/{user_id(user)}/role", json={"role": "admin"}
    )
    assert response.status_code == 401


def test_role_switch_is_admin_only(setup):
    client, db, user, _, factory = setup
    other = factory(db)
    db.commit()
    response = client.post(
        f"{BASE}/users/{user_id(other)}/role",
        json={"role": "admin"},
        headers=user,
    )
    assert response.status_code == 403
    assert db.get(User, user_id(other)).role == "user"


@pytest.mark.parametrize("path", LISTS)
@pytest.mark.parametrize("query", ["?limit=0", "?limit=101", "?offset=-1"])
def test_lists_reject_bad_pagination(setup, path, query):
    client, _, _, admin, _ = setup
    response = client.get(f"{BASE}{path}{query}", headers=admin)
    assert response.status_code == 422


# --- users ------------------------------------------------------------------


def test_users_list_fields_and_project_count(setup):
    client, db, user, admin, _ = setup
    uid = user_id(user)
    db.add_all([Project(owner_id=uid, name=f"P {n}") for n in range(3)])
    db.commit()

    page = get_page(client, admin, "/users", "?limit=100")
    rows = {row["id"]: row for row in page["items"]}

    assert set(rows[str(uid)]) == {
        "id", "email", "role", "is_active", "created_at", "project_count",
    }
    assert rows[str(uid)]["project_count"] == 3
    assert rows[str(uid)]["role"] == "user"
    assert rows[str(user_id(admin))]["project_count"] == 0
    assert rows[str(user_id(admin))]["role"] == "admin"


def test_users_list_paginates_newest_first(setup):
    client, db, _, admin, factory = setup
    before = get_page(client, admin, "/users")["total"]
    ids = []
    for n in range(3):
        headers = factory(db)
        uid = user_id(headers)
        db.execute(
            update(User)
            .where(User.id == uid)
            .values(created_at=datetime.now(timezone.utc) + timedelta(days=1 + n))
        )
        ids.append(str(uid))
    db.commit()

    first = get_page(client, admin, "/users", "?limit=2")
    second = get_page(client, admin, "/users", "?limit=2&offset=2")

    assert first["total"] == before + 3
    assert (first["limit"], first["offset"]) == (2, 0)
    assert [row["id"] for row in first["items"]] == [ids[2], ids[1]]
    assert second["items"][0]["id"] == ids[0]


# --- skills -----------------------------------------------------------------


def test_skills_list_by_status(setup):
    client, db, user, admin, _ = setup
    uid = user_id(user)
    published = add_skill(db, uid, at=T0 + timedelta(days=400))
    taken = add_skill(db, uid, taken_down=True, at=T0 + timedelta(days=401))
    draft = add_skill(db, uid, public=False, at=T0 + timedelta(days=402))
    db.commit()

    def ids(status):
        page = get_page(client, admin, "/skills", f"?status={status}&limit=100")
        return {row["id"] for row in page["items"]}

    assert str(published.id) in ids("published")
    assert str(taken.id) not in ids("published")
    assert str(taken.id) in ids("taken_down")
    assert str(published.id) not in ids("taken_down")
    assert {str(published.id), str(taken.id)} <= ids("all")
    assert str(draft.id) not in ids("all") | ids("published") | ids("taken_down")


def test_skills_list_fields(setup):
    client, db, user, admin, _ = setup
    uid = user_id(user)
    taken = add_skill(db, uid, taken_down=True, at=T0 + timedelta(days=500))
    db.commit()

    page = get_page(client, admin, "/skills", "?status=taken_down&limit=1")
    row = page["items"][0]

    assert row["id"] == str(taken.id)
    assert set(row) == {
        "id", "name", "status", "owner_id", "owner_email", "author_deleted",
        "created_at", "taken_down_at", "takedown_reason",
    }
    assert row["status"] == "taken_down"
    assert row["owner_id"] == str(uid)
    assert row["owner_email"] == db.get(User, uid).email
    assert row["author_deleted"] is False
    assert row["takedown_reason"] == "Breaks the content policy"


def test_skills_list_rejects_unknown_status(setup):
    client, _, _, admin, _ = setup
    response = client.get(f"{BASE}/skills?status=draft", headers=admin)
    assert response.status_code == 422


def test_skill_without_owner_shows_author_deleted():
    skill = Skill(
        id=uuid4(),
        user_id=None,
        name="Orphan",
        is_public=True,
        created_at=T0,
    )
    item = admin_service.skill_item(skill, None)

    assert item.author_deleted is True
    assert item.owner_id is None
    assert item.owner_email is None
    assert item.status == "published"


@pytest.mark.skipif(
    not Skill.__table__.c.user_id.nullable,
    reason="skills.user_id is NOT NULL until the account-deletion change lands",
)
def test_skills_list_with_null_owner(setup):
    client, db, _, admin, _ = setup
    at = T0 + timedelta(days=600)
    orphan = Skill(user_id=None, name="Orphan skill", is_public=True, created_at=at)
    if hasattr(Skill, "author_deleted_at"):
        # The account-deletion change pairs a NULL owner with this timestamp.
        orphan.author_deleted_at = at
    db.add(orphan)
    db.commit()

    row = get_page(client, admin, "/skills", "?status=published&limit=1")["items"][0]

    assert row["id"] == str(orphan.id)
    assert row["author_deleted"] is True
    assert row["owner_id"] is None
    assert row["owner_email"] is None


# --- blocked attempts -------------------------------------------------------


def test_blocked_attempts_list(setup):
    client, db, user, admin, _ = setup
    uid = user_id(user)
    gone = uuid4()
    before = get_page(client, admin, "/blocked-attempts")["total"]
    older = SafetyBlockLog(
        user_id=uid, project_id=uuid4(), stage="analyze",
        error_code="request_blocked", category="weapons", calls=1,
        input_tokens=120, output_tokens=8, cost_usd=0.0012,
        created_at=T0 + timedelta(days=700),
    )
    newer = SafetyBlockLog(
        user_id=gone, project_id=uuid4(), design_run_id=uuid4(),
        stage="clarify", error_code="request_blocked", category=None,
        created_at=T0 + timedelta(days=701),
    )
    db.add_all([older, newer])
    db.commit()

    page = get_page(client, admin, "/blocked-attempts", "?limit=2")

    assert page["total"] == before + 2
    assert [row["id"] for row in page["items"]] == [str(newer.id), str(older.id)]
    first, second = page["items"]
    assert set(first) == {
        "id", "created_at", "user_id", "user_email", "project_id",
        "design_run_id", "stage", "error_code", "category", "calls",
        "input_tokens", "output_tokens", "cost_usd",
    }
    assert first["user_email"] is None
    assert second["user_email"] == db.get(User, uid).email
    assert second["category"] == "weapons"
    assert second["input_tokens"] == 120


def test_blocked_attempts_has_no_text_column():
    """The log must never hold request text; the list cannot expose any."""

    columns = set(SafetyBlockLog.__table__.columns.keys())
    assert not columns & {"request_text", "text", "answers", "message", "prompt"}


# --- takedowns --------------------------------------------------------------


def add_takedown(db, skill_id, admin_id, at):
    event_id = uuid4()
    db.execute(
        text("""
            INSERT INTO moderation_audit_log
                (id, skill_id, admin_id, action, reason, created_at)
            VALUES (:id, :skill_id, :admin_id, 'takedown', :reason, :at)
        """),
        {
            "id": event_id, "skill_id": skill_id, "admin_id": admin_id,
            "reason": "Copied from a paid course", "at": at,
        },
    )
    return event_id


def test_takedowns_list(setup):
    client, db, user, admin, _ = setup
    aid = user_id(admin)
    skill = add_skill(db, user_id(user), taken_down=True)
    older = add_takedown(db, skill.id, aid, T0 + timedelta(days=800))
    newer = add_takedown(db, uuid4(), uuid4(), T0 + timedelta(days=801))
    db.commit()

    page = get_page(client, admin, "/takedowns", "?limit=2")

    assert [row["id"] for row in page["items"]] == [str(newer), str(older)]
    first, second = page["items"]
    assert set(first) == {
        "id", "skill_id", "skill_name", "admin_id", "admin_email",
        "reason", "created_at",
    }
    assert first["skill_name"] is None and first["admin_email"] is None
    assert second["skill_name"] == skill.name
    assert second["admin_email"] == db.get(User, aid).email
    assert second["reason"] == "Copied from a paid course"

    rest = get_page(client, admin, "/takedowns", "?limit=1&offset=1")
    assert rest["items"][0]["id"] == str(older)
    assert rest["total"] == page["total"] >= 2


# --- role switch ------------------------------------------------------------


def set_role(client, headers, target, role):
    return client.post(
        f"{BASE}/users/{target}/role", json={"role": role}, headers=headers
    )


def test_admin_promotes_and_demotes_a_user(setup):
    client, db, user, admin, _ = setup
    uid = user_id(user)

    response = set_role(client, admin, uid, "admin")
    assert response.status_code == 200, response.text
    assert response.json()["role"] == "admin"
    assert response.json()["id"] == str(uid)
    assert client.get(f"{BASE}/users", headers=user).status_code == 200

    response = set_role(client, admin, uid, "user")
    assert response.status_code == 200
    assert response.json()["role"] == "user"
    # require_admin reads the role from the database on every request.
    assert client.get(f"{BASE}/users", headers=user).status_code == 403


def test_same_role_is_a_no_op(setup):
    client, _, user, admin, _ = setup
    response = set_role(client, admin, user_id(user), "user")
    assert response.status_code == 200
    assert response.json()["role"] == "user"


def test_admin_cannot_demote_self(setup):
    client, db, _, admin, _ = setup
    aid = user_id(admin)
    response = set_role(client, admin, aid, "user")
    assert response.status_code == 409
    # The detail is unchanged; the code is added for clients.
    assert response.json() == {
        "detail": admin_service.CANNOT_CHANGE_OWN_ROLE,
        "error_code": "cannot_change_own_role",
    }
    assert db.get(User, aid).role == "admin"


def test_role_switch_unknown_user_and_bad_role(setup):
    client, _, user, admin, _ = setup
    assert set_role(client, admin, uuid4(), "admin").status_code == 404
    assert set_role(client, admin, user_id(user), "owner").status_code == 422
    response = client.post(
        f"{BASE}/users/{user_id(user)}/role",
        json={"role": "admin", "extra": 1},
        headers=admin,
    )
    assert response.status_code == 422


def test_last_active_admin_cannot_be_demoted(setup):
    _, db, _, admin, factory = setup
    aid = user_id(admin)
    inactive = user_id(factory(db, role="admin", is_active=False))
    db.execute(
        update(User)
        .where(User.role == "admin", User.id.not_in([aid, inactive]))
        .values(role="user")
    )
    db.commit()

    # The inactive admin does not count as another administrator.
    with pytest.raises(HTTPException) as refused:
        admin_service.ensure_another_active_admin(db, db.get(User, aid))
    assert refused.value.status_code == 409
    assert refused.value.detail == admin_service.LAST_ADMIN_REQUIRED
    assert isinstance(refused.value, CodedHTTPException)
    assert refused.value.error_code == "last_admin_required"

    db.execute(update(User).where(User.id == inactive).values(is_active=True))
    db.commit()
    admin_service.ensure_another_active_admin(db, db.get(User, aid))


def test_demoted_admin_in_flight_cannot_change_roles(setup):
    """Two admins demoting each other: the second request is refused."""

    _, db, _, admin, factory = setup
    first = db.get(User, user_id(admin))
    second = db.get(User, user_id(factory(db, role="admin")))
    target = user_id(factory(db))
    db.commit()

    admin_service.set_user_role(db, first, second.id, "user")

    # `second` passed require_admin before the demotion and now acts on a
    # stale object; the check under the lock refuses it.
    with pytest.raises(HTTPException) as refused:
        admin_service.set_user_role(db, second, first.id, "user")
    assert refused.value.status_code == 403
    with pytest.raises(HTTPException):
        admin_service.set_user_role(db, second, target, "admin")
    assert db.get(User, first.id).role == "admin"
    assert db.get(User, target).role == "user"


def test_role_lock_matches_admin_bootstrap():
    source = (Path(__file__).parents[1] / "app" / "admin.py").read_text(
        encoding="utf-8"
    )
    assert f"pg_advisory_xact_lock({admin_service.ADMIN_ROLE_LOCK_KEY})" in source


def test_role_change_is_logged_without_email(setup, caplog):
    client, db, user, admin, _ = setup
    uid = user_id(user)
    with caplog.at_level("INFO", logger="backend.app.services.admin"):
        assert set_role(client, admin, uid, "admin").status_code == 200

    messages = [r.getMessage() for r in caplog.records]
    assert any(
        f"target={uid}" in m and "old_role=user new_role=admin" in m
        for m in messages
    )
    assert not any(db.get(User, uid).email in m for m in messages)

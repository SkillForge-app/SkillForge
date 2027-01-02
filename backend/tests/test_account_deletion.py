"""P2-6: DELETE /auth/me deletes the account and everything it owns."""

from datetime import datetime, timezone
from secrets import token_urlsafe
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from backend.app.core.browser_session import COOKIE_NAME
from backend.app.core.config import settings
from backend.app.db.models import (
    OAuthIdentity,
    Package,
    Project,
    Rating,
    SafetyBlockLog,
    Skill,
    SkillRequest,
    SkillVersion,
    User,
)
from backend.app.db.session import engine
from backend.app.services.package_storage import PackageStorage
from backend.tests.database_guard import is_safe_test_database
from backend.tests.deletion_fixtures import (
    TEST_PASSWORD,
    api_client,
    build_project_tree,
    make_user,
    remaining,
)

pytestmark = pytest.mark.skipif(
    not is_safe_test_database(engine.url.render_as_string(hide_password=False)),
    reason="Dedicated test database required",
)

ME = "/api/v1/auth/me"


@pytest.fixture(autouse=True)
def environment(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", token_urlsafe(48))
    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(
        PackageStorage, "from_env", classmethod(lambda cls: PackageStorage(Mock()))
    )


@pytest.fixture
def setup():
    with api_client() as (client, db):
        yield client, db


def delete_me(client, headers, **body):
    return client.request("DELETE", ME, headers=headers, json=body)


def add_skill(db, owner_id, *, public=False, **fields):
    skill = Skill(
        user_id=owner_id,
        name=f"p2-6-{uuid4()}",
        description="test skill",
        is_public=public,
        **fields,
    )
    db.add(skill)
    db.flush()
    version = SkillVersion(skill_id=skill.id, version_number=1, spec_data={"k": "v"})
    db.add(version)
    db.flush()
    return skill, version


def test_wrong_password_is_refused_then_rate_limited(setup):
    client, db = setup
    user, headers = make_user(db)
    db.commit()

    for _ in range(settings.AUTH_DELETE_PER_USER_PER_MINUTE):
        response = delete_me(client, headers, password="not-the-password")
        assert response.status_code == 403, response.text
        assert response.json()["error_code"] == "password_incorrect"

    response = delete_me(client, headers, password=TEST_PASSWORD)

    assert response.status_code == 429
    assert response.json()["error_code"] == "rate_limited"
    assert int(response.headers["Retry-After"]) >= 1
    db.expire_all()
    assert db.get(User, user.id) is not None


def test_missing_password_is_refused(setup):
    client, db = setup
    _, headers = make_user(db)
    db.commit()

    response = delete_me(client, headers)

    assert response.status_code == 403
    assert response.json()["error_code"] == "password_incorrect"


def test_unknown_fields_are_rejected(setup):
    client, db = setup
    _, headers = make_user(db)
    db.commit()

    response = delete_me(client, headers, password=TEST_PASSWORD, force=True)

    assert response.status_code == 422


def test_without_login_answers_401(setup):
    client, _ = setup
    assert delete_me(client, {}, password=TEST_PASSWORD).status_code == 401


def test_account_delete_removes_what_the_user_owns_and_detaches_kept_skills(setup):
    client, db = setup
    user, headers = make_user(db)
    other, other_headers = make_user(db)
    admin, _ = make_user(db, role="admin")

    tree = build_project_tree(db, user.id)
    second = build_project_tree(db, user.id)

    request = SkillRequest(user_id=user.id, request_text="my private request")
    db.add(request)
    db.flush()

    public, public_v = add_skill(db, user.id, public=True, request_id=request.id)
    taken_down, _ = add_skill(
        db,
        user.id,
        taken_down_at=datetime.now(timezone.utc),
        taken_down_by=admin.id,
        takedown_reason="test takedown",
    )
    held, _ = add_skill(db, user.id, retention_hold=True, retention_hold_reason="legal")
    packaged, packaged_v = add_skill(db, user.id)
    db.add(
        Package(
            skill_version_id=packaged_v.id,
            target_platform="claude_code",
            storage_key=f"{packaged.id}/1/claude_code/package.zip",
            checksum="c" * 64,
        )
    )
    draft, draft_v = add_skill(db, user.id)

    others_skill, others_v = add_skill(db, other.id, public=True)
    given = Rating(user_id=user.id, skill_version_id=others_v.id, score=4)
    received = Rating(user_id=other.id, skill_version_id=public_v.id, score=5)
    on_draft = Rating(user_id=other.id, skill_version_id=draft_v.id, score=3)
    identity = OAuthIdentity(
        user_id=user.id, provider="github", provider_user_id=str(uuid4())
    )
    db.add_all([given, received, on_draft, identity])
    db.commit()

    email, user_id, other_id = user.email, user.id, other.id
    ids = {
        name: row.id
        for name, row in {
            "request": request, "identity": identity, "given": given,
            "received": received, "on_draft": on_draft, "draft": draft,
            "draft_v": draft_v, "others_skill": others_skill,
        }.items()
    }
    kept_ids = [row.id for row in (public, taken_down, held, packaged)]

    response = delete_me(client, headers, password=TEST_PASSWORD)

    assert response.status_code == 204, response.text
    db.expire_all()

    assert db.get(User, user_id) is None
    assert not any(remaining(db, tree).values())
    assert not any(remaining(db, second).values())
    assert db.get(SkillRequest, ids["request"]) is None
    assert db.get(OAuthIdentity, ids["identity"]) is None
    assert db.get(Rating, ids["given"]) is None

    for kept_id in kept_ids:
        skill = db.get(Skill, kept_id)
        assert skill is not None
        assert skill.user_id is None
        assert skill.author_deleted_at is not None
        assert skill.request_id is None

    assert db.get(Skill, ids["draft"]) is None
    assert db.get(SkillVersion, ids["draft_v"]) is None
    assert db.get(Rating, ids["on_draft"]) is None

    # Other users' data stays.
    assert db.get(Rating, ids["received"]) is not None
    assert db.get(Skill, ids["others_skill"]).user_id == other_id
    assert db.get(User, other_id) is not None
    assert db.get(SafetyBlockLog, tree.safety_block_id) is not None

    # The published skill is still readable, with the author marked deleted.
    response = client.get(f"/api/v1/registry/skills/{kept_ids[0]}", headers=other_headers)
    assert response.status_code == 200, response.text
    assert response.json()["user_id"] is None
    assert response.json()["author_deleted"] is True

    # The old token no longer works, and the email is free again.
    assert client.get(ME, headers=headers).status_code == 401
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": TEST_PASSWORD, "full_name": "Back Again"},
    )
    assert response.status_code == 201, response.text


def test_oauth_only_account_confirms_with_its_email(setup):
    client, db = setup
    user, headers = make_user(db, password=None)
    db.commit()
    user_id, email = user.id, user.email

    response = delete_me(client, headers, confirm_email="someone-else@example.com")
    assert response.status_code == 403
    assert response.json()["error_code"] == "confirmation_mismatch"

    # A password does not stand in for the email on an account without one.
    response = delete_me(client, headers, password=TEST_PASSWORD)
    assert response.status_code == 403
    assert response.json()["error_code"] == "confirmation_mismatch"

    response = delete_me(client, headers, confirm_email=f"  {email.upper()} ")
    assert response.status_code == 204, response.text
    db.expire_all()
    assert db.get(User, user_id) is None


def test_busy_project_blocks_the_whole_account_delete(setup):
    client, db = setup
    user, headers = make_user(db)
    idle = build_project_tree(db, user.id)
    busy = build_project_tree(db, user.id, job_status="running")
    request = SkillRequest(user_id=user.id, request_text="kept while busy")
    db.add(request)
    db.commit()

    response = delete_me(client, headers, password=TEST_PASSWORD)

    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "project_busy"
    db.expire_all()
    assert db.get(User, user.id) is not None
    assert all(remaining(db, idle).values())
    assert all(remaining(db, busy).values())
    assert db.get(SkillRequest, request.id) is not None


def deactivate_other_admins(db, keep):
    db.execute(
        update(User)
        .where(User.role == "admin", User.id.not_in(keep))
        .values(is_active=False)
    )


def test_last_admin_cannot_delete_the_account(setup):
    client, db = setup
    admin, headers = make_user(db, role="admin")
    deactivate_other_admins(db, [admin.id])
    db.commit()

    response = delete_me(client, headers, password=TEST_PASSWORD)

    assert response.status_code == 409
    assert response.json()["error_code"] == "last_admin"
    db.expire_all()
    assert db.get(User, admin.id) is not None


def test_admin_with_another_admin_can_delete(setup):
    client, db = setup
    admin, headers = make_user(db, role="admin")
    second, _ = make_user(db, role="admin")
    deactivate_other_admins(db, [admin.id, second.id])
    db.commit()
    admin_id = admin.id

    response = delete_me(client, headers, password=TEST_PASSWORD)

    assert response.status_code == 204, response.text
    db.expire_all()
    assert db.get(User, admin_id) is None


def test_admin_delete_takes_the_admin_role_lock(setup):
    """While the P1-8 role switch holds its lock, an admin's delete waits
    (5 s lock timeout) and then answers busy, instead of counting admins
    beside it."""
    from sqlalchemy import text

    from backend.app.services.admin import ADMIN_ROLE_LOCK_KEY

    client, db = setup
    admin, headers = make_user(db, role="admin")
    make_user(db, role="admin")
    db.commit()
    admin_id = admin.id

    with engine.connect() as other:
        other.execute(text("SELECT pg_advisory_lock(:key)"), {"key": ADMIN_ROLE_LOCK_KEY})
        try:
            response = delete_me(client, headers, password=TEST_PASSWORD)
        finally:
            other.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": ADMIN_ROLE_LOCK_KEY})

    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "project_busy"

    db.expire_all()
    assert db.get(User, admin_id) is not None


def test_projects_of_other_users_are_untouched(setup):
    client, db = setup
    user, headers = make_user(db)
    other, _ = make_user(db)
    theirs = build_project_tree(db, other.id)
    db.commit()

    assert delete_me(client, headers, password=TEST_PASSWORD).status_code == 204
    assert all(remaining(db, theirs).values())
    assert db.scalar(select(Project.owner_id).where(Project.id == theirs.project_id)) == other.id


def test_author_deleted_needs_both_columns(setup):
    _, db = setup
    user, _ = make_user(db)
    skill, _ = add_skill(db, user.id)
    db.commit()

    skill.user_id = None
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


# ---------------------------------------------------------------------------
# Browser session (cookie + CSRF + Origin)
# ---------------------------------------------------------------------------


@pytest.fixture
def browser(monkeypatch):
    redis = MagicMock()
    sessions = {}

    def store(key, value, **kwargs):
        sessions[key] = value
        return True

    redis.set.side_effect = store
    redis.get.side_effect = sessions.get
    redis.delete.side_effect = lambda key: int(sessions.pop(key, None) is not None)
    redis.ttl.side_effect = lambda key: 1800 if key in sessions else -2

    import backend.app.api.routes.auth as auth_routes
    import backend.app.core.auth_dependencies as auth_dependencies

    monkeypatch.setattr(auth_routes, "redis_connection", redis)
    monkeypatch.setattr(auth_dependencies, "redis_connection", redis)
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "https://testserver")

    with api_client(base_url="https://testserver") as (client, db):
        yield client, db, sessions


def test_browser_delete_needs_csrf_and_origin_and_clears_the_session(browser):
    client, db, sessions = browser
    user, _ = make_user(db)
    db.commit()
    user_id = user.id
    origin = {"Origin": "https://testserver"}

    response = client.post(
        "/api/v1/auth/browser/login",
        json={"email": user.email, "password": TEST_PASSWORD},
        headers=origin,
    )
    assert response.status_code == 200, response.text
    csrf = response.json()["csrf_token"]
    assert sessions

    # No CSRF token.
    response = client.request(
        "DELETE", ME, json={"password": TEST_PASSWORD}, headers=origin
    )
    assert response.status_code == 403

    # CSRF token but a foreign origin.
    response = client.request(
        "DELETE",
        ME,
        json={"password": TEST_PASSWORD},
        headers={"X-CSRF-Token": csrf, "Origin": "https://evil.example"},
    )
    assert response.status_code == 403
    db.expire_all()
    assert db.get(User, user_id) is not None

    response = client.request(
        "DELETE",
        ME,
        json={"password": TEST_PASSWORD},
        headers={"X-CSRF-Token": csrf, **origin},
    )

    assert response.status_code == 204, response.text
    assert COOKIE_NAME in response.headers["set-cookie"]
    assert "max-age=0" in response.headers["set-cookie"].lower()
    assert sessions == {}
    db.expire_all()
    assert db.get(User, user_id) is None

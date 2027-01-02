"""P0: GET /registry/skills/{id}/versions/{n}/package streams a published version's package."""

import io
import zipfile
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from backend.app.core.auth_dependencies import get_current_user
from backend.app.db.models import Package, SkillVersion, User
from backend.app.main import app
from backend.app.services import compilation_service
from backend.tests.test_registry_api import BASE, create, publish
from backend.tests.test_registry_api import setup as setup


def package_url(skill_id, version=1, platform="claude_code"):
    return f"{BASE}/{skill_id}/versions/{version}/package?platform={platform}"


def published_skill(client):
    skill = create(client)
    publish(client, skill["id"])
    return skill


def as_user(user):
    app.dependency_overrides[get_current_user] = lambda: user


def take_down(client, db, skill_id, admin):
    admin.role = "admin"
    db.commit()
    as_user(admin)

    response = client.post(
        f"{BASE}/{skill_id}/takedown",
        json={"reason": "Policy violation"},
    )

    assert response.status_code == 200, response.text


def first_version(db, skill_id):
    version = db.scalar(
        select(SkillVersion).where(SkillVersion.skill_id == UUID(skill_id))
    )
    assert version is not None
    return version


def test_published_skill_package_for_any_signed_in_user(setup):
    client, _, _, other = setup
    skill = published_skill(client)

    as_user(other)
    response = client.get(package_url(skill["id"]))

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"] == (
        f'attachment; filename="{skill["name"]}-v1-claude_code.zip"'
    )

    names = zipfile.ZipFile(io.BytesIO(response.content)).namelist()
    assert any(name.endswith("SKILL.md") for name in names)

    # Deterministic: the same version and platform give the same bytes.
    assert client.get(package_url(skill["id"])).content == response.content


def test_every_target_platform_is_served(setup):
    client, _, _, _ = setup
    skill = published_skill(client)

    claude = client.get(package_url(skill["id"], platform="claude_code"))
    codex = client.get(package_url(skill["id"], platform="codex"))

    assert claude.status_code == 200
    assert codex.status_code == 200
    assert claude.content != codex.content


def test_platform_not_in_targets_is_not_found(setup):
    client, _, _, _ = setup
    skill = published_skill(client)

    # The fixture spec targets claude and codex only.
    response = client.get(package_url(skill["id"], platform="chatgpt"))

    assert response.status_code == 404
    assert response.json()["detail"] == (
        "This skill version has no package for this platform"
    )


@pytest.mark.parametrize(
    "query",
    ["?platform=claude", "?platform=unknown", ""],
)
def test_unknown_or_missing_platform_is_rejected(setup, query):
    client, _, _, _ = setup
    skill = published_skill(client)

    response = client.get(f"{BASE}/{skill['id']}/versions/1/package{query}")

    assert response.status_code == 422


@pytest.mark.parametrize("version", ["0", "-1", "abc"])
def test_invalid_version_number_is_rejected(setup, version):
    client, _, _, _ = setup
    skill = published_skill(client)

    assert client.get(package_url(skill["id"], version=version)).status_code == 422


def test_unknown_skill_or_version_is_not_found(setup):
    client, _, _, _ = setup
    skill = published_skill(client)

    assert client.get(package_url(uuid4())).status_code == 404

    response = client.get(package_url(skill["id"], version=2))
    assert response.status_code == 404
    assert response.json()["detail"] == "Skill version not found"


def test_unauthenticated_is_rejected(setup):
    client, _, _, _ = setup
    skill = published_skill(client)

    app.dependency_overrides.pop(get_current_user)

    assert client.get(package_url(skill["id"])).status_code == 401


def test_private_skill_only_for_owner_and_admin(setup):
    client, db, owner, other = setup
    skill = create(client)

    assert client.get(package_url(skill["id"])).status_code == 200

    as_user(other)
    response = client.get(package_url(skill["id"]))
    assert response.status_code == 404
    assert response.json()["detail"] == "Skill not found"

    other.role = "admin"
    db.commit()
    assert client.get(package_url(skill["id"])).status_code == 200


def test_taken_down_skill_is_conflict_for_owner_and_admin(setup):
    client, db, owner, admin = setup
    skill = published_skill(client)
    take_down(client, db, skill["id"], admin)

    response = client.get(package_url(skill["id"]))
    assert response.status_code == 409
    assert response.json()["detail"] == "Skill is under administrative moderation"

    as_user(owner)
    response = client.get(package_url(skill["id"]))
    assert response.status_code == 409


def test_private_taken_down_skill_is_not_found_for_others(setup):
    client, db, _, admin = setup
    skill = published_skill(client)
    take_down(client, db, skill["id"], admin)

    # A takedown makes the skill private; a caller who cannot see it gets 404, not 409.
    stranger = User(
        email=f"{uuid4()}@example.com",
        full_name="Stranger",
        role="user",
    )
    db.add(stranger)
    db.commit()

    as_user(stranger)
    response = client.get(package_url(skill["id"]))

    assert response.status_code == 404
    assert response.json()["detail"] == "Skill not found"


def test_package_claimed_by_retention_is_gone(setup):
    client, db, _, _ = setup
    skill = published_skill(client)
    version = first_version(db, skill["id"])

    package = Package(
        skill_version_id=version.id,
        target_platform="claude_code",
        storage_key=f"{skill['id']}/1/claude_code/package.zip",
        checksum="c" * 64,
    )
    db.add(package)
    db.commit()

    assert client.get(package_url(skill["id"])).status_code == 200

    package.deletion_status = "pending_deletion"
    package.pending_deletion_at = datetime.now(timezone.utc)
    db.commit()

    response = client.get(package_url(skill["id"]))
    assert response.status_code == 410
    assert response.json()["detail"] == (
        "This package was removed by the retention policy"
    )

    # Only the claimed platform is gone.
    assert client.get(package_url(skill["id"], platform="codex")).status_code == 200


def test_compiler_failure_is_conflict(setup, monkeypatch):
    client, _, _, _ = setup
    skill = published_skill(client)

    class BrokenCompiler:
        def compile(self, spec, **kwargs):
            raise ValueError("Invalid SkillSpec")

    monkeypatch.setitem(compilation_service.COMPILERS, "claude_code", BrokenCompiler)

    response = client.get(package_url(skill["id"]))

    assert response.status_code == 409
    assert response.json()["detail"] == "Package unavailable for this skill version"

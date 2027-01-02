"""P2-6: DELETE /projects/{id} deletes the project and everything it owns."""

import os
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from backend.app.core.config import settings
from backend.app.db.models import Project, SafetyBlockLog, StorageDeletion
from backend.app.db.session import engine
from backend.app.services import storage_purge
from backend.app.services.account_deletion import ACCOUNT_DELETE_TABLES, SKILL_DELETE_TABLES
from backend.app.services.package_storage import PackageStorage
from backend.app.services.project_deletion import DELETE_ORDER
from backend.tests.database_guard import is_safe_test_database
from backend.tests.deletion_fixtures import (
    api_client,
    build_project_tree,
    make_user,
    remaining,
)

pytestmark = pytest.mark.skipif(
    not is_safe_test_database(engine.url.render_as_string(hide_password=False)),
    reason="Dedicated test database required",
)

URL = "/api/v1/projects"


@pytest.fixture
def storage(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", token_urlsafe(48))
    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)
    client = Mock()
    monkeypatch.setattr(
        PackageStorage, "from_env", classmethod(lambda cls: PackageStorage(client))
    )
    return client


@pytest.fixture
def setup(storage):
    with api_client() as (client, db):
        yield client, db


def artifact_dirs(root, tree):
    return [
        root / str(tree.compilation_id),
        root / "workspaces" / str(tree.compilation_id),
        root / "benchmark_runs" / str(tree.evaluation_run_id),
    ]


def queued(db, targets):
    db.expire_all()
    return db.execute(
        select(StorageDeletion).where(StorageDeletion.target.in_(targets))
    ).scalars().all()


def test_delete_removes_the_whole_project_and_its_files(setup, storage):
    client, db = setup
    owner, headers = make_user(db)
    tree = build_project_tree(db, owner.id)
    db.commit()

    for folder in artifact_dirs(settings.ARTIFACTS_DIR, tree):
        folder.mkdir(parents=True)
        (folder / "file.txt").write_text("x", encoding="utf-8")

    response = client.delete(f"{URL}/{tree.project_id}", headers=headers)

    assert response.status_code == 204, response.text
    assert not any(remaining(db, tree).values()), remaining(db, tree)
    assert not any(path.exists() for path in artifact_dirs(settings.ARTIFACTS_DIR, tree))
    storage.delete_object.assert_called_once_with(
        Bucket="skillforge-packages", Key=tree.object_key
    )
    assert queued(db, [tree.object_key, str(tree.compilation_id)]) == []

    # P0-1 design: the block record holds ids only and outlives the project.
    assert db.get(SafetyBlockLog, tree.safety_block_id) is not None


@pytest.mark.parametrize(
    "kind,status",
    [
        ("design", "queued"),
        ("design", "running"),
        ("design", "retry_later"),
        ("job", "queued"),
        ("job", "running"),
        ("evaluation", "queued"),
        ("evaluation", "running"),
        ("optimization", "queued"),
        ("optimization", "running"),
    ],
)
def test_work_in_progress_answers_project_busy(setup, storage, kind, status):
    client, db = setup
    owner, headers = make_user(db)
    tree = build_project_tree(db, owner.id, **{f"{kind}_status": status})
    db.commit()

    response = client.delete(f"{URL}/{tree.project_id}", headers=headers)

    assert response.status_code == 409, response.text
    assert response.json() == {
        "detail": "Project has work queued or running; try again when it finishes",
        "error_code": "project_busy",
    }
    assert all(remaining(db, tree).values())
    storage.delete_object.assert_not_called()


@pytest.mark.parametrize(
    "design_status", ["needs_input", "awaiting_decision", "blocked", "failed"]
)
@pytest.mark.parametrize("job_status", ["failed", "cancelled"])
def test_idle_work_does_not_block(setup, design_status, job_status):
    client, db = setup
    owner, headers = make_user(db)
    tree = build_project_tree(
        db, owner.id, design_status=design_status, job_status=job_status
    )
    db.commit()

    response = client.delete(f"{URL}/{tree.project_id}", headers=headers)

    assert response.status_code == 204, response.text
    assert not any(remaining(db, tree).values())


@pytest.mark.parametrize("optimization_status", ["completed", "failed", "cancelled"])
def test_finished_optimization_is_deleted_with_the_project(setup, optimization_status):
    """BE-22: an optimization run points at the spec, its best candidate and
    the evaluation run; it goes first, so the RESTRICT keys never fire."""
    client, db = setup
    owner, headers = make_user(db)
    tree = build_project_tree(db, owner.id, optimization_status=optimization_status)
    db.commit()

    response = client.delete(f"{URL}/{tree.project_id}", headers=headers)

    assert response.status_code == 204, response.text
    assert not any(remaining(db, tree).values()), remaining(db, tree)


def test_other_user_gets_404_and_nothing_is_deleted(setup):
    client, db = setup
    owner, _ = make_user(db)
    _, stranger = make_user(db)
    tree = build_project_tree(db, owner.id)
    db.commit()

    response = client.delete(f"{URL}/{tree.project_id}", headers=stranger)

    assert response.status_code == 404
    assert all(remaining(db, tree).values())


def test_admin_can_delete_any_project(setup):
    client, db = setup
    owner, _ = make_user(db)
    _, admin = make_user(db, role="admin")
    tree = build_project_tree(db, owner.id)
    db.commit()

    response = client.delete(f"{URL}/{tree.project_id}", headers=admin)

    assert response.status_code == 204, response.text
    assert not any(remaining(db, tree).values())


def test_empty_project_is_deleted(setup):
    client, db = setup
    owner, headers = make_user(db)
    project = Project(name="empty", owner_id=owner.id)
    db.add(project)
    db.commit()

    response = client.delete(f"{URL}/{project.id}", headers=headers)

    assert response.status_code == 204
    db.expire_all()
    assert db.get(Project, project.id) is None


def test_storage_failure_keeps_the_row_for_the_purge_command(setup, monkeypatch):
    client, db = setup
    owner, headers = make_user(db)
    tree = build_project_tree(db, owner.id)
    db.commit()

    def unavailable(cls):
        raise RuntimeError("S3 storage is not configured")

    monkeypatch.setattr(PackageStorage, "from_env", classmethod(unavailable))

    response = client.delete(f"{URL}/{tree.project_id}", headers=headers)

    # The rows are gone; only the object waits.
    assert response.status_code == 204, response.text
    assert not any(remaining(db, tree).values())

    [row] = queued(db, [tree.object_key])
    assert row.kind == "s3_package"
    assert row.reason == "project_deleted"
    assert row.attempts == 1
    assert row.last_error == "RuntimeError"
    assert row.next_attempt_at > datetime.now(timezone.utc)

    # The folders were removed in the same pass: they do not need S3.
    assert queued(db, [str(tree.compilation_id)]) == []

    # Later, with storage back, the purge command's pass removes it.
    client_mock = Mock()
    result = storage_purge.purge_storage(
        db,
        storage_factory=lambda: PackageStorage(client_mock),
        now=datetime.now(timezone.utc) + timedelta(days=2),
    )

    assert result.removed >= 1
    client_mock.delete_object.assert_called_once_with(
        Bucket="skillforge-packages", Key=tree.object_key
    )
    assert queued(db, [tree.object_key]) == []


def test_purge_refuses_registry_keys_and_paths_outside_artifacts(setup, tmp_path):
    _, db = setup
    registry_key = f"{uuid4()}/3/claude_code/package.zip"
    rows = [
        StorageDeletion(kind="s3_package", target=registry_key, reason="project_deleted"),
        StorageDeletion(kind="artifact_dir", target="../outside", reason="project_deleted"),
        StorageDeletion(kind="artifact_dir", target="workspaces", reason="project_deleted"),
    ]
    db.add_all(rows)
    db.commit()
    client_mock = Mock()

    result = storage_purge.purge_storage(
        db,
        [row.id for row in rows],
        storage_factory=lambda: PackageStorage(client_mock),
    )

    assert result.failed == 3
    client_mock.delete_object.assert_not_called()
    db.expire_all()
    assert {db.get(StorageDeletion, row.id).last_error for row in rows} == {"UnsafeTarget"}


def test_purge_stops_trying_s3_after_the_first_failure(setup):
    _, db = setup
    keys = [f"{uuid4()}/{uuid4()}/{'b' * 64}/package.zip" for _ in range(3)]
    rows = [
        StorageDeletion(kind="s3_package", target=key, reason="project_deleted")
        for key in keys
    ]
    db.add_all(rows)
    db.commit()
    client_mock = Mock()
    client_mock.delete_object.side_effect = ConnectionError("unreachable")

    result = storage_purge.purge_storage(
        db,
        [row.id for row in rows],
        storage_factory=lambda: PackageStorage(client_mock),
    )

    assert result.failed == 1
    assert client_mock.delete_object.call_count == 1
    db.expire_all()
    assert sorted(db.get(StorageDeletion, row.id).attempts for row in rows) == [0, 0, 1]


def test_backoff_grows_and_is_capped():
    assert storage_purge.backoff(1) == timedelta(minutes=2)
    assert storage_purge.backoff(3) == timedelta(minutes=8)
    assert storage_purge.backoff(50) == timedelta(days=1)


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_remove_artifact_dir_refuses_a_symlink(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "artifacts"
    root.mkdir()
    name = str(uuid4())
    (root / name).symlink_to(outside, target_is_directory=True)

    with pytest.raises(storage_purge.UnsafeTarget):
        storage_purge.remove_artifact_dir(name, root)

    assert outside.exists()


def test_remove_artifact_dir_accepts_a_missing_folder(tmp_path):
    storage_purge.remove_artifact_dir(f"benchmark_runs/{uuid4()}", tmp_path)


def test_purge_command_exit_codes(setup, monkeypatch):
    _, db = setup
    import backend.app.db.session as session_module

    monkeypatch.setattr(session_module, "SessionLocal", lambda: nullcontext(db))

    good = StorageDeletion(
        kind="artifact_dir", target=str(uuid4()), reason="account_deleted"
    )
    db.add(good)
    db.commit()
    assert storage_purge.main() == 0

    bad = StorageDeletion(kind="artifact_dir", target="..", reason="account_deleted")
    db.add(bad)
    db.commit()
    assert storage_purge.main() == 1


# ---------------------------------------------------------------------------
# Foreign key coverage: a table added later that points at something these
# deletes remove must be handled in the code (or cascade), or this fails.
# ---------------------------------------------------------------------------

FOREIGN_KEYS = text(
    """
    SELECT conrelid::regclass::text AS child,
           confrelid::regclass::text AS parent,
           confdeltype
    FROM pg_constraint
    WHERE contype = 'f'
    """
)


def uncovered(db, parents, handled):
    rows = db.execute(FOREIGN_KEYS).all()
    return sorted(
        f"{row.child} -> {row.parent}"
        for row in rows
        if row.parent in parents
        and row.child not in handled
        and row.confdeltype not in {"c", "n"}  # CASCADE or SET NULL
    )


def test_every_key_into_a_project_is_covered_by_the_delete_order(setup):
    _, db = setup
    assert uncovered(db, set(DELETE_ORDER), set(DELETE_ORDER)) == []


def test_every_key_into_a_user_is_covered_by_the_account_delete(setup):
    _, db = setup
    assert uncovered(db, {"users"}, ACCOUNT_DELETE_TABLES) == []


def test_every_key_into_a_deleted_draft_skill_is_covered(setup):
    _, db = setup
    assert uncovered(db, {"skills", "skill_versions"}, SKILL_DELETE_TABLES) == []

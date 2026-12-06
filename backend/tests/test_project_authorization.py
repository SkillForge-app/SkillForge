from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from backend.app.core.authorization import (
    can_access_project,
    require_project_access,
)
from backend.app.db.models import Project, User


def make_user(role="user"):
    return User(
        id=uuid4(),
        role=role,
        is_active=True,
    )


def test_owner_can_access_project():
    user = make_user()
    project = Project(id=uuid4(), owner_id=user.id)

    assert can_access_project(project, user)


def test_other_user_cannot_access_project():
    owner = make_user()
    other = make_user()
    project = Project(id=uuid4(), owner_id=owner.id)

    assert not can_access_project(project, other)


def test_admin_can_access_project():
    owner = make_user()
    admin = make_user("admin")
    project = Project(id=uuid4(), owner_id=owner.id)

    assert can_access_project(project, admin)


def test_unowned_project_denied_to_normal_user():
    user = make_user()
    project = Project(id=uuid4(), owner_id=None)

    assert not can_access_project(project, user)


def test_admin_can_access_legacy_project():
    admin = make_user("admin")
    project = Project(id=uuid4(), owner_id=None)

    assert can_access_project(project, admin)


def test_require_project_access_returns_project():
    user = make_user()
    project = Project(id=uuid4(), owner_id=user.id)

    db = Mock()
    db.get.return_value = project

    assert require_project_access(db, project.id, user) is project


def test_missing_project_returns_404():
    user = make_user()
    db = Mock()
    db.get.return_value = None

    with pytest.raises(HTTPException) as exc:
        require_project_access(db, uuid4(), user)

    assert exc.value.status_code == 404


def test_cross_user_project_access_returns_404():
    owner = make_user()
    other = make_user()

    project = Project(id=uuid4(), owner_id=owner.id)

    db = Mock()
    db.get.return_value = project

    with pytest.raises(HTTPException) as exc:
        require_project_access(db, project.id, other)

    assert exc.value.status_code == 404
    assert exc.value.detail == "Project not found"

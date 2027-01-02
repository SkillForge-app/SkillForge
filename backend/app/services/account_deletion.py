"""P2-6: delete a user and everything they own.

Order, in one transaction, after the user row is locked:
  1. the last active administrator is refused (409 last_admin), under the
     P1-8 admin role lock
  2. every project the user owns is locked and checked for queued or running
     work (409 project_busy: nothing is deleted), then deleted with
     project_deletion.delete_project_rows
  3. the ratings the user gave
  4. the user's skills:
       kept, owner detached (user_id NULL, author_deleted_at set, request_id
       NULL): public, taken down, on retention hold, or with package rows.
       Other users' ratings on them stay.
       deleted: private drafts without packages, with their versions, the
       ratings on those versions and their embeddings (these cascade).
  5. skill_requests, 6. oauth_identities, 7. the user
Files queued by the project deletes are purged by the caller after commit.

Sessions and tokens: JWTs are not stored and browser sessions have no per-user
index; get_current_user answers 401 to both once the user row is gone.

Left on purpose, with plain UUIDs and no text: safety_block_log (P0-1),
moderation_audit_log.admin_id and skills.taken_down_by.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, cast
from uuid import UUID

from sqlalchemy import CursorResult, Delete, delete, exists, func, or_, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from backend.app.api.coded_errors import CodedHTTPException
from backend.app.db.models import (
    OAuthIdentity,
    Package,
    Project,
    Rating,
    Skill,
    SkillRequest,
    SkillVersion,
    User,
)
from backend.app.services.admin import ADMIN_ROLE_LOCK_KEY
from backend.app.services.project_deletion import (
    delete_project_rows,
    ensure_not_busy,
    is_lock_timeout,
    lock_project,
    project_busy,
    set_lock_timeout,
)


# Tables whose keys into users this delete handles. The FK coverage test in
# backend/tests/test_project_deletion.py fails when a new key is not covered.
ACCOUNT_DELETE_TABLES = frozenset(
    {"projects", "ratings", "skills", "skill_requests", "oauth_identities"}
)

# Tables pointing at skills or skill_versions that the draft delete handles:
# versions and ratings are deleted; a skill with packages is kept, never
# deleted; embeddings cascade.
SKILL_DELETE_TABLES = frozenset({"skill_versions", "ratings", "packages"})


@dataclass
class AccountDeletion:
    user_id: UUID
    counts: dict[str, int] = field(default_factory=dict)
    storage_ids: list[UUID] = field(default_factory=list)


def account_busy() -> CodedHTTPException:
    """Another change to this account (or to the admin roles) holds a lock:
    the same 409 as busy work, so clients say "try again shortly"."""
    return CodedHTTPException(
        status_code=409,
        detail="The account is being changed; try again shortly",
        error_code="project_busy",
    )


def last_admin() -> CodedHTTPException:
    return CodedHTTPException(
        status_code=409,
        detail="The only administrator cannot delete the account",
        error_code="last_admin",
    )


def delete_account(db: Session, user_id: UUID) -> AccountDeletion:
    """Delete the user's rows; the caller commits, then purges storage."""
    set_lock_timeout(db)
    result = AccountDeletion(user_id=user_id)

    try:
        user = db.scalar(select(User).where(User.id == user_id).with_for_update())
    except OperationalError as exc:
        if is_lock_timeout(exc):
            raise project_busy() from None
        raise

    if user is None:
        raise account_busy()

    if user.role == "admin":
        # The lock the P1-8 role switch and the first-admin bootstrap take, so
        # a demotion and this delete never count administrators at the same
        # time. The other admin rows are locked too: two admins deleting
        # themselves at once cannot both pass.
        try:
            db.execute(
                text("SELECT pg_advisory_xact_lock(:key)"),
                {"key": ADMIN_ROLE_LOCK_KEY},
            )
        except OperationalError as exc:
            if is_lock_timeout(exc):
                raise account_busy() from None
            raise

        others = db.scalar(
            select(func.count())
            .select_from(
                select(User.id)
                .where(
                    User.role == "admin",
                    User.is_active.is_(True),
                    User.id != user_id,
                )
                .with_for_update()
                .subquery()
            )
        )

        if not others:
            raise last_admin()

    # 2. Projects: lock all (in id order), check all, then delete.
    project_ids = list(
        db.execute(
            select(Project.id).where(Project.owner_id == user_id).order_by(Project.id)
        ).scalars().all()
    )

    projects = []

    for project_id in project_ids:
        project = lock_project(db, project_id)

        if project is not None:
            ensure_not_busy(db, project_id)
            projects.append(project)

    for project in projects:
        deletion = delete_project_rows(db, project, reason="account_deleted")
        result.storage_ids.extend(deletion.storage_ids)

        for name, count in deletion.counts.items():
            result.counts[name] = result.counts.get(name, 0) + count

    def remove(name: str, statement: Delete) -> None:
        outcome = cast(CursorResult[Any], db.execute(statement))
        result.counts[name] = result.counts.get(name, 0) + (outcome.rowcount or 0)

    # 3. Ratings the user gave.
    remove("ratings", delete(Rating).where(Rating.user_id == user_id))

    # 4. Skills: keep what others can see or what moderation and retention
    # still need; delete private drafts.
    skills = db.execute(
        select(Skill).where(Skill.user_id == user_id).with_for_update()
    ).scalars().all()

    has_packages = (
        exists()
        .where(Package.skill_version_id == SkillVersion.id)
        .where(SkillVersion.skill_id == Skill.id)
    )

    kept_ids = set(
        db.execute(
            select(Skill.id).where(
                Skill.user_id == user_id,
                or_(
                    Skill.is_public.is_(True),
                    Skill.taken_down_at.is_not(None),
                    Skill.retention_hold.is_(True),
                    has_packages,
                ),
            )
        ).scalars().all()
    )

    draft_ids = [skill.id for skill in skills if skill.id not in kept_ids]

    if kept_ids:
        outcome = cast(
            CursorResult[Any],
            db.execute(
                update(Skill)
                .where(Skill.id.in_(kept_ids))
                .values(
                    user_id=None,
                    author_deleted_at=datetime.now(timezone.utc),
                    request_id=None,
                )
                .execution_options(synchronize_session=False)
            ),
        )
        result.counts["skills_detached"] = outcome.rowcount or 0

    if draft_ids:
        draft_versions = select(SkillVersion.id).where(
            SkillVersion.skill_id.in_(draft_ids)
        )
        remove(
            "ratings",
            delete(Rating).where(Rating.skill_version_id.in_(draft_versions)),
        )
        remove(
            "skill_versions",
            delete(SkillVersion).where(SkillVersion.skill_id.in_(draft_ids)),
        )
        remove("skills_deleted", delete(Skill).where(Skill.id.in_(draft_ids)))

    # 5-7.
    remove(
        "skill_requests",
        delete(SkillRequest).where(SkillRequest.user_id == user_id),
    )
    remove(
        "oauth_identities",
        delete(OAuthIdentity).where(OAuthIdentity.user_id == user_id),
    )

    db.expunge(user)
    remove("users", delete(User).where(User.id == user_id))

    return result

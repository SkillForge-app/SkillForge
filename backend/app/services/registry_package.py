"""P0: the package of a published registry skill version, built on demand.

No code writes registry packages to object storage yet, so a published version's package is
compiled from its stored SkillSpec. The compilers and the ZIP builder are deterministic: the same
version and platform always give the same bytes. A `packages` row, when one exists, still decides
retention: once retention has claimed it, the version is no longer served.
"""

import re
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.compiler.reference_files import without_references
from backend.app.db.models import Package, Skill, SkillVersion, User
from backend.app.services.compilation_service import COMPILERS
from backend.app.services.moderation_blocklist import (
    ensure_package_not_blocked,
    ensure_spec_not_blocked,
    lock_moderation_transaction,
)
from backend.app.services.package_builder import BuiltPackage, build_package
from backend.app.services.retention_lifecycle import package_download_allowed

RegistryPlatform = Literal["claude_code", "codex", "chatgpt", "generic"]

# SkillSpec targets name Claude Code "claude"; compilers and packages call it "claude_code".
_TARGET_PLATFORMS = {
    "claude": "claude_code",
    "codex": "codex",
    "chatgpt": "chatgpt",
    "generic": "generic",
}

_SAFE_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _visible_skill(db: Session, skill_id: UUID, user: User) -> Skill:
    """Return the skill if the caller may see it; 409 if it is taken down.

    Visibility comes first: a caller who cannot see the skill gets 404 even when it is taken
    down, so the endpoint does not reveal takedowns of skills the caller never had access to.
    """
    skill = db.get(Skill, skill_id)

    if skill is None or (
        not skill.is_public
        and skill.user_id != user.id
        and user.role != "admin"
    ):
        raise HTTPException(status_code=404, detail="Skill not found")

    if skill.taken_down_at is not None:
        raise HTTPException(
            status_code=409,
            detail="Skill is under administrative moderation",
        )

    return skill


def build_registry_package(
    db: Session,
    skill_id: UUID,
    version_number: int,
    platform: RegistryPlatform,
    user: User,
) -> tuple[Skill, SkillVersion, BuiltPackage]:
    lock_moderation_transaction(db)

    skill = _visible_skill(db, skill_id, user)

    version = db.scalar(
        select(SkillVersion).where(
            SkillVersion.skill_id == skill.id,
            SkillVersion.version_number == version_number,
        )
    )

    if version is None:
        raise HTTPException(status_code=404, detail="Skill version not found")

    targets = version.spec_data.get("targets") if isinstance(version.spec_data, dict) else None
    platforms = {
        _TARGET_PLATFORMS[target]
        for target in (targets if isinstance(targets, list) else [])
        if isinstance(target, str) and target in _TARGET_PLATFORMS
    }

    if platform not in platforms:
        raise HTTPException(
            status_code=404,
            detail="This skill version has no package for this platform",
        )

    stored = db.scalar(
        select(Package).where(
            Package.skill_version_id == version.id,
            Package.target_platform == platform,
        )
    )

    if stored is not None and not package_download_allowed(stored):
        raise HTTPException(
            status_code=410,
            detail="This package was removed by the retention policy",
        )

    ensure_spec_not_blocked(db, version.spec_data)

    try:
        # The registry stores a spec, not its reference files: its package lists none, so it
        # never names a file it does not hold (compiler/reference_files.py).
        generated = COMPILERS[platform]().compile(without_references(version.spec_data))
        package = build_package(
            {name: content.encode("utf-8") for name, content in generated.items()}
        )
    except ValueError:
        raise HTTPException(
            status_code=409,
            detail="Package unavailable for this skill version",
        ) from None

    ensure_package_not_blocked(db, package.checksum)

    return skill, version, package


def package_filename(skill: Skill, version: SkillVersion, platform: str) -> str:
    name = skill.name if _SAFE_NAME.fullmatch(skill.name or "") else "skill"
    return f"{name}-v{version.version_number}-{platform}.zip"

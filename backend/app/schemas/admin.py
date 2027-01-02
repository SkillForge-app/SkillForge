"""P1-8: response models of the admin list endpoints.

Each model names every field it returns, so no other column (a password hash,
a full name, request text) can reach the response. The only personal data is
an email address.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.auth import UserRole
from backend.app.schemas.safety import SafetyErrorCode

AdminSkillStatus = Literal["published", "taken_down"]
AdminSkillFilter = Literal["published", "taken_down", "all"]


class AdminPage(BaseModel):
    total: int = Field(description="Rows that match, over all pages.")
    limit: int
    offset: int


class AdminUserItem(BaseModel):
    id: UUID
    email: str
    role: UserRole
    is_active: bool
    created_at: datetime
    project_count: int = Field(description="Projects this user owns.")


class AdminUserPage(AdminPage):
    items: list[AdminUserItem]


class AdminSkillItem(BaseModel):
    id: UUID
    name: str
    status: AdminSkillStatus
    owner_id: UUID | None = Field(
        description="Empty when the author's account was deleted."
    )
    owner_email: str | None = Field(
        description="Empty when the author's account was deleted."
    )
    author_deleted: bool = Field(
        description="True when the skill has no owner account any more."
    )
    created_at: datetime
    taken_down_at: datetime | None
    takedown_reason: str | None


class AdminSkillPage(AdminPage):
    items: list[AdminSkillItem]


class AdminBlockedAttemptItem(BaseModel):
    """One row of safety_block_log. The log holds no request text."""

    id: UUID
    created_at: datetime
    user_id: UUID
    user_email: str | None = Field(
        description="Empty when the user no longer exists."
    )
    project_id: UUID
    design_run_id: UUID | None
    stage: Literal["analyze", "clarify"]
    error_code: SafetyErrorCode
    category: str | None
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class AdminBlockedAttemptPage(AdminPage):
    items: list[AdminBlockedAttemptItem]


class AdminTakedownItem(BaseModel):
    """One takedown from moderation_audit_log."""

    id: UUID
    skill_id: UUID
    skill_name: str | None = Field(
        description="Empty when the skill row no longer exists."
    )
    admin_id: UUID
    admin_email: str | None = Field(
        description="Empty when the administrator no longer exists."
    )
    reason: str
    created_at: datetime


class AdminTakedownPage(AdminPage):
    items: list[AdminTakedownItem]


class AdminRoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: UserRole

"""BE-11 to BE-13: Merge backend migration heads."""

revision = "be13_be18_merge_heads"
down_revision = (
    "be13_skill_request_cost",
    "be18_job_trace_context",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

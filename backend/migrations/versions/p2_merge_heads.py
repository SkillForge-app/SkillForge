"""Merge the BE-22, reference-files and P2-6 migration heads.

#111 (BE-22, be22_p0_merge) and #229 (ref_files_spec_versions) merged into Backend at the same
time, each on its own head; P2-6 (p2_account_delete) is a third. No schema change.

Revision ID: p2_merge_heads
Revises: be22_p0_merge, ref_files_spec_versions, p2_account_delete
"""

from collections.abc import Sequence

revision: str = "p2_merge_heads"
down_revision: str | Sequence[str] | None = (
    "be22_p0_merge",
    "ref_files_spec_versions",
    "p2_account_delete",
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

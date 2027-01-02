"""Merge the BE-22 and reference-files migration heads

#111 (be22_p0_merge) and #229 (ref_files_spec_versions) each followed p0_safety_block_log and
were merged into Backend one after the other, leaving two heads: `alembic upgrade head`
refused to run. This joins them; it changes no schema.

Revision ID: ref_files_be22_merge
Revises: be22_p0_merge, ref_files_spec_versions
Create Date: 2027-01-02 18:55:00.000000

"""
from typing import Sequence, Union



# revision identifiers, used by Alembic.
revision: str = 'ref_files_be22_merge'
down_revision: Union[str, Sequence[str], None] = ('be22_p0_merge', 'ref_files_spec_versions')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass

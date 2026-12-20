"""BE-14 merge retention and ledger migration heads

Revision ID: be14_retention_merge
Revises: be_retention_hold, be14_ledger_replay_fk
Create Date: 2026-12-20 16:40:10.190585

"""
from typing import Sequence, Union



# revision identifiers, used by Alembic.
revision: str = 'be14_retention_merge'
down_revision: Union[str, Sequence[str], None] = ('be_retention_hold', 'be14_ledger_replay_fk')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass

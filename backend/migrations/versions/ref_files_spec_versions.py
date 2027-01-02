"""Persist the reference files of a spec version (AI-13 on the live path).

The AI design step returns the Markdown of every `knowledge.references[].file` of its spec
(StepResult.reference_files); the compilers put them in the package.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "ref_files_spec_versions"
down_revision = "p0_safety_block_log"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "spec_versions",
        sa.Column(
            "reference_files",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("spec_versions", "reference_files")

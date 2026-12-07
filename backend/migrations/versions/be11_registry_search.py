"""BE-11: Skill registry search indexes."""

from alembic import op

revision = "be11_registry_search"
down_revision = "be10_merge_heads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.execute("""
        CREATE INDEX idx_skills_fulltext
        ON skills USING GIN (
            to_tsvector(
                'english',
                name || ' ' || coalesce(description, '')
            )
        )
    """)

    op.execute("""
        CREATE TABLE skill_registry_embeddings (
            skill_id UUID PRIMARY KEY
                REFERENCES skills(id) ON DELETE CASCADE,
            skill_version_id UUID NOT NULL
                REFERENCES skill_versions(id) ON DELETE CASCADE,
            embedding vector(384) NOT NULL,
            embedding_model VARCHAR(255) NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    op.execute("""
        CREATE INDEX idx_registry_embedding_cosine
        ON skill_registry_embeddings
        USING hnsw (embedding vector_cosine_ops)
        WITH (m = 16, ef_construction = 64)
    """)


def downgrade() -> None:
    op.execute("DROP TABLE skill_registry_embeddings")
    op.execute("DROP INDEX idx_skills_fulltext")

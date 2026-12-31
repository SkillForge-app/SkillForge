from backend.app.db.base import Base
from backend.app.db.models import Rating, SkillVersion, User


def test_required_tables():
    expected = {
        "users",
        "skill_requests",
        "jobs",
        "skills",
        "skill_versions",
        "packages",
        "ratings",
    }
    assert expected.issubset(Base.metadata.tables)


def test_user_role_constraint():
    assert "chk_user_role" in {
        c.name for c in User.__table__.constraints
    }


def test_skill_version_constraints():
    assert {
        "uq_skill_version_number",
        "chk_skill_version_positive",
    }.issubset({
        c.name for c in SkillVersion.__table__.constraints
    })


def test_rating_constraints():
    assert {
        "uq_rating_user_version",
        "chk_rating_score",
    }.issubset({
        c.name for c in Rating.__table__.constraints
    })


def test_safety_block_log_stores_no_request_text():
    """P0-1: only ids, stage, error_code, category, usage and created_at."""
    table = Base.metadata.tables["safety_block_log"]

    assert set(table.columns.keys()) == {
        "id",
        "user_id",
        "project_id",
        "design_run_id",
        "stage",
        "error_code",
        "category",
        "calls",
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "created_at",
    }

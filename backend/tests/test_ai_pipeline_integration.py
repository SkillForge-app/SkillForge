import pytest

from backend.app.db.models import Project, DesignRun, SpecVersion
from backend.app.db.session import SessionLocal
from backend.app.pipeline.core_adapter import CorePipeline
from backend.app.services import design_runs
from backend.app.spec.validator import validate_spec


def test_ai_pipeline_persists_valid_skill(monkeypatch):
    pytest.importorskip("core.pipeline")

    monkeypatch.setattr(
        design_runs,
        "get_pipeline",
        lambda: CorePipeline(fake=True),
    )

    with SessionLocal() as db:
        project = Project(name="BE-07 Integration Test")
        db.add(project)
        db.commit()
        project_id = project.id

        try:
            run = design_runs.create_run(
                db,
                project_id,
                "Create an AI engineer skill",
                ["claude"],
            )

            run_id = run.id

            design_runs.execute_start_job(str(run_id))

            db.expire_all()
            result = db.get(DesignRun, run_id)

            assert result is not None
            assert result.status == "completed"
            assert result.error_code is None
            assert result.spec_version_id is not None
            assert len(result.progress) > 0
            assert result.completed_at is not None

            version = db.get(
                SpecVersion,
                result.spec_version_id,
            )

            assert version is not None
            assert version.project_id == project_id
            assert version.version_number == 1
            assert validate_spec(version.spec_data).ok

            # A duplicate execution must not create another version.
            design_runs.execute_start_job(str(run_id))

            assert db.query(SpecVersion).filter(
                SpecVersion.project_id == project_id
            ).count() == 1

        finally:
            db.rollback()

            db.query(DesignRun).filter(
                DesignRun.project_id == project_id
            ).delete(synchronize_session=False)

            db.query(SpecVersion).filter(
                SpecVersion.project_id == project_id
            ).delete(synchronize_session=False)

            db.query(Project).filter(
                Project.id == project_id
            ).delete(synchronize_session=False)

            db.commit()



def test_clarification_persists_and_resumes(monkeypatch):
    pytest.importorskip("core.pipeline")

    from core.llm import FakeGateway, use_fake

    analysis = {
        "kind": "task",
        "domain": "writing/press-releases",
        "risk": "low",
        "mentioned_targets": [],
        "summary": "Writes press releases.",
        "needs_clarification": False,
        "questions": [],
    }

    questions = [
        {"id": "q1", "text": "Who is it for?", "about": "audience"},
        {"id": "q2", "text": "What should it produce?", "about": "outputs"},
        {"id": "q3", "text": "Which platforms?", "about": "platforms"},
    ]

    gateway = FakeGateway()

    gateway.register(
        "analysis/request",
        {
            **analysis,
            "needs_clarification": True,
            "questions": questions,
        },
    )

    monkeypatch.setattr(
        design_runs,
        "get_pipeline",
        lambda: CorePipeline(fake=False),
    )

    with SessionLocal() as db:
        project = Project(name="BE-07 Clarification Test")
        db.add(project)
        db.commit()
        project_id = project.id

        try:
            run = design_runs.create_run(
                db, project_id, "help", ["claude"]
            )

            run_id = run.id

            with use_fake(gateway):
                design_runs.execute_start_job(str(run_id))

                db.expire_all()
                result = db.get(DesignRun, run_id)

                assert result is not None
                assert result.status == "needs_input"
                assert result.analyzed is not None
                assert len(result.analyzed["questions"]) == 3
                assert result.spec_version_id is None

                previous_calls = result.usage["calls"]

                gateway.register("analysis/request", analysis)

                assert design_runs.claim_for_answers(db, run_id)

                design_runs.execute_answers_job(
                    str(run_id),
                    [{"question_id": "q1", "text": "Our PR team"}],
                )

                db.expire_all()
                result = db.get(DesignRun, run_id)

                assert result is not None
                assert result.status == "completed"
                assert result.spec_version_id is not None
                assert result.usage["calls"] > previous_calls
                assert result.completed_at is not None

                version = db.get(
                    SpecVersion, result.spec_version_id
                )

                assert version is not None
                assert validate_spec(version.spec_data).ok

        finally:
            db.rollback()

            db.query(DesignRun).filter(
                DesignRun.project_id == project_id
            ).delete(synchronize_session=False)

            db.query(SpecVersion).filter(
                SpecVersion.project_id == project_id
            ).delete(synchronize_session=False)

            db.query(Project).filter(
                Project.id == project_id
            ).delete(synchronize_session=False)

            db.commit()

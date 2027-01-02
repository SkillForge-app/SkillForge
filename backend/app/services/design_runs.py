"""Store and drive design runs: the database side of pipeline/runner.py.

The API starts a run and returns at once (202); `execute_start` and `execute_answers` then run in
a FastAPI b
ackground task, in the API process. That is enough for the demo. When the queue is
chosen (compose.yaml: RQ, recommended), these two functions are what the worker calls instead.
They block the event loop for the few milliseconds of each database write; the pipeline's own
network calls are awaited as normal.
"""
import asyncio
from backend.app.pipeline.ai_environment import apply_ai_environment
from backend.app.pipeline.core_adapter import get_pipeline
from backend.app.services.initialization_retry import retry_initialization
import copy
import logging
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from rq import get_current_job
from rq.timeouts import JobTimeoutException
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app.core.job_platform import classify_platform
from backend.app.core.load_test_safety import require_fake_ai
from backend.app.core.job_cost import calculate_job_cost, read_usage_cost
from backend.app.core.job_observability import JobObservation, observe_queue_job
from backend.app.db.models import DesignRun, Project, SpecVersion
from backend.app.services.job_lock import acquire_job_lock
from backend.app.pipeline import runner
from backend.app.pipeline.outcome import DesignPipeline
from backend.app.pipeline.runner import TERMINAL_STATUSES, RunState

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AbstractContextManager[Session]]

INTERNAL_ERROR_MESSAGE = "Something went wrong on our side. Please try again in a few minutes."


@contextmanager
def session_scope():
    """A session for a background task, which runs after the request's own session is closed."""
    from backend.app.db.session import SessionLocal

    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def get_session_factory() -> SessionFactory:
    """FastAPI dependency. Tests replace it so background work uses the test's transaction."""
    return session_scope


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_run(
    db: Session,
    project_id: UUID,
    request_text: str,
    targets: Sequence[str],
    *,
    initial_usage: dict[str, Any] | None = None,
    safety_conditions: Sequence[str] = (),
    analyzed: dict[str, Any] | None = None,
    gap_check_enabled: bool = False,
    initial_status: str = "queued",
    initial_step: str | None = None,
) -> DesignRun:
    run = DesignRun(
        project_id=project_id,
        request_text=request_text,
        selected_targets=list(targets),
        status=initial_status,
        gap_check_enabled=gap_check_enabled,
        step=initial_step,
        analyzed=analyzed,
        queue_job_id=(
            str(uuid4()) if initial_status == "queued" else None
        ),
        progress=[],
        issues=[],
        usage=dict(initial_usage or {}),
        safety_conditions=list(safety_conditions),
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def claim_for_answers(
    db: Session,
    run_id: UUID,
    queue_job_id: str | None = None,
) -> bool:
    """Move needs_input -> running in one statement, so two answer requests cannot both win."""
    claimed = (
        db.query(DesignRun)
        .filter(DesignRun.id == run_id, DesignRun.status == "needs_input")
        .update(
            {
                "status": "running",
                "updated_at": _now(),
                "queue_job_id": queue_job_id or str(uuid4()),
            },
            synchronize_session=False,
        )
    )
    db.commit()
    return claimed == 1


def existing_skill_names(db: Session, project_id: UUID) -> list[str]:
    """Skill names used by other projects, so the Architect picks a name that is still free."""
    rows = (
        db.query(SpecVersion.spec_data["skill"]["name"].astext)
        .filter(SpecVersion.project_id != project_id)
        .distinct()
        .all()
    )
    return sorted(name for (name,) in rows if name)


def to_state(run: DesignRun) -> RunState:
    return RunState(
        status=run.status,
        skill_id=str(run.id),
        step=run.step,
        analyzed=copy.deepcopy(run.analyzed) if run.analyzed is not None else None,
        progress=list(run.progress or []),
        user_message=run.user_message,
        error_code=run.error_code,
        issues=list(run.issues or []),
        usage={**(run.usage or {})},
        safety_conditions=list(run.safety_conditions or []),
    )


def apply_state(run: DesignRun, state: RunState) -> None:
    # New objects every time: SQLAlchemy does not see changes made inside a JSONB value.
    run.status = state.status
    run.step = state.step
    run.analyzed = copy.deepcopy(state.analyzed) if state.analyzed is not None else None
    run.progress = list(state.progress)
    run.issues = list(state.issues)
    run.usage = dict(state.usage)
    run.safety_conditions = list(state.safety_conditions)
    run.user_message = state.user_message
    run.error_code = state.error_code
    run.updated_at = _now()
    if state.status in TERMINAL_STATUSES and run.completed_at is None:
        run.completed_at = run.updated_at


def carried_reference_files(
    db: Session, project_id: UUID, spec: dict[str, Any]
) -> dict[str, str]:
    """For a spec version made by hand (an edit, or a gap-check choice): the project's latest
    reference files at the paths this spec still lists. A reference without one makes its
    package fail ("Missing reference file"), never a package that names a file it lacks."""
    latest = (
        db.query(SpecVersion)
        .filter(SpecVersion.project_id == project_id)
        .order_by(SpecVersion.version_number.desc())
        .first()
    )
    if latest is None:
        return {}
    listed = {
        reference.get("file")
        for reference in (spec.get("knowledge") or {}).get("references") or []
    }
    return {
        path: text
        for path, text in (latest.reference_files or {}).items()
        if path in listed
    }


def add_spec_version(
    db: Session,
    project_id: UUID,
    spec: dict[str, Any],
    *,
    descriptions: dict[str, str] | None = None,
    reference_files: dict[str, str] | None = None,
) -> SpecVersion:
    # Serialize version allocation for the same project.
    db.query(Project).filter(
        Project.id == project_id
    ).with_for_update().one()

    latest = (
        db.query(func.max(SpecVersion.version_number))
        .filter(SpecVersion.project_id == project_id)
        .scalar()
    )
    version = SpecVersion(
        project_id=project_id,
        version_number=(latest or 0) + 1,
        spec_data=spec,
        descriptions=dict(descriptions or {}),
        reference_files=dict(reference_files or {}),
    )
    db.add(version)
    db.flush()
    return version


def _saver(db: Session, run: DesignRun) -> Callable[[RunState], None]:
    def save(state: RunState) -> None:
        apply_state(run, state)
        # The spec version and the "completed" status are committed together, so a client that
        # sees "completed" always finds the version.
        if state.status == "completed" and state.spec is not None and run.spec_version_id is None:
            run.spec_version_id = add_spec_version(
                db,
                run.project_id,
                state.spec,
                descriptions=state.descriptions,
                reference_files=state.reference_files,
            ).id
        db.commit()

    return save

async def execute_start(
    session_factory: SessionFactory,
    pipeline: DesignPipeline,
    run_id: UUID,
) -> None:
    def call(db: Session, run: DesignRun, save: Callable[[RunState], None]):
        state = to_state(run)
        names = existing_skill_names(db, run.project_id)

        if run.step == "design":
            return runner.continue_screened_design(
                pipeline, state, names, save=save
            )

        return runner.start(
            pipeline,
            state,
            run.request_text,
            run.selected_targets,
            names,
            save=save,
        )

    await _execute(session_factory, run_id, call)



async def execute_answers(
    session_factory: SessionFactory,
    pipeline: DesignPipeline,
    run_id: UUID,
    answers: Sequence[dict[str, Any]],
) -> None:
    def call(db: Session, run: DesignRun, save: Callable[[RunState], None]):
        state = to_state(run)

        if run.step == "design":
            return runner.continue_screened_design(
                pipeline,
                state,
                existing_skill_names(db, run.project_id),
                save=save,
            )

        # claim_for_answers already moved the row to "running"; the runner expects the state the
        # run was claimed from.
        state.status = "needs_input"
        return runner.answer(
            pipeline, state, answers, existing_skill_names(db, run.project_id), save=save
        )

    await _execute(session_factory, run_id, call)


async def _execute(session_factory: SessionFactory, run_id: UUID, call: Callable[..., Any]) -> None:
    with session_factory() as db:
        run = db.get(DesignRun, run_id)
        if run is None:
            logger.error("Design run %s vanished before it could start", run_id)
            return

        try:
            await call(db, run, _saver(db, run))
        except JobTimeoutException:
            db.rollback()
            raise
        except Exception:
            # Details go to the log only; the user gets the generic message.
            logger.error("Design run %s crashed", run_id)
            db.rollback()
            run = db.get(DesignRun, run_id)
            if run is not None:
                run.status = "failed"
                run.error_code = "internal_error"
                run.user_message = INTERNAL_ERROR_MESSAGE
                run.updated_at = _now()
                run.completed_at = run.updated_at
                db.commit()
def _mark_pipeline_initialization_failed(run_id: UUID) -> None:
    with session_scope() as db:
        run = db.get(DesignRun, run_id)

        if run is None:
            logger.error(
                "Design run %s not found after pipeline initialization failure",
                run_id,
            )
            return

        run.status = "failed"
        run.error_code = "pipeline_initialization_failed"
        run.user_message = "The design service could not start. Please try again later."
        run.updated_at = _now()
        run.completed_at = run.updated_at
        db.commit()


def _is_current_queue_execution(
    run_id: UUID,
    expected_status: str,
    *,
    expected_step: str | tuple[str, ...] | None = None,
) -> bool:
    job = get_current_job()

    with session_scope() as db:
        run = db.get(DesignRun, run_id)

        if run is None or run.status != expected_status:
            return False

        if expected_step is not None:
            allowed_steps = (
                (expected_step,)
                if isinstance(expected_step, str)
                else expected_step
            )

            if run.step not in allowed_steps:
                return False

        if job is not None and run.queue_job_id != job.id:
            logger.warning(
                "Ignoring stale execution for design run %s",
                run_id,
            )
            return False

        return True


def _read_design_observation(
    run_id: UUID,
    observation: JobObservation,
    before: float | None,
) -> None:
    try:
        with session_scope() as db:
            run = db.get(DesignRun, run_id)

            if run is None:
                return

            if run.status in {
                "completed",
                "failed",
                "needs_input",
                "blocked",
                "retry_later",
            }:
                observation.status = run.status

            observation.cost_usd = calculate_job_cost(
                before,
                read_usage_cost(run.usage),
            )
    except JobTimeoutException:
        raise
    except Exception:
        logger.warning("Design observation unavailable")


def _read_design_platform(run_id: UUID) -> str:
    try:
        with session_scope() as db:
            run = db.get(DesignRun, run_id)

            if run is None:
                return "unknown"

            return classify_platform(run.selected_targets)

    except JobTimeoutException:
        raise
    except Exception:
        logger.warning("Design platform observation unavailable")
        return "unknown"


def _read_design_cost(run_id: UUID) -> float | None:
    try:
        with session_scope() as db:
            run = db.get(DesignRun, run_id)

            if run is None:
                return None

            if run.usage == {}:
                return 0.0

            return read_usage_cost(run.usage)
    except JobTimeoutException:
        raise
    except Exception:
        logger.warning("Design cost observation unavailable")
        return None


def _execute_start_job_locked(run_id: str) -> None:
    parsed_run_id = UUID(run_id)

    with observe_queue_job("design", run_id) as observation:
        if not _is_current_queue_execution(parsed_run_id, "queued"):
            return

        observation.platform = _read_design_platform(parsed_run_id)
        before = _read_design_cost(parsed_run_id)

        try:
            try:
                job = get_current_job()
                if job is not None and job.meta.get("load_test") is True:
                    require_fake_ai()

                # AI's budgets, deadlines and rate limits for SKILLFORGE_ENV (real mode only).
                apply_ai_environment()
                pipeline = retry_initialization(get_pipeline)
            except JobTimeoutException:
                raise
            except Exception:
                logger.error(
                    "Failed to initialize pipeline for design run %s",
                    parsed_run_id,
                )
                _mark_pipeline_initialization_failed(parsed_run_id)
                observation.status = "failed"
                return

            asyncio.run(
                execute_start(
                    session_scope,
                    pipeline,
                    parsed_run_id,
                )
            )
        except Exception:
            raise
        else:
            _read_design_observation(
                parsed_run_id,
                observation,
                before,
            )


def _execute_answers_job_locked(
    run_id: str,
    answers: list[dict[str, Any]],
) -> None:
    parsed_run_id = UUID(run_id)

    with observe_queue_job("design", run_id) as observation:
        if not _is_current_queue_execution(
            parsed_run_id,
            "running",
            expected_step=("analyze", "design"),
        ):
            return

        observation.platform = _read_design_platform(parsed_run_id)
        before = _read_design_cost(parsed_run_id)

        try:
            try:
                job = get_current_job()
                if job is not None and job.meta.get("load_test") is True:
                    require_fake_ai()

                # AI's budgets, deadlines and rate limits for SKILLFORGE_ENV (real mode only).
                apply_ai_environment()
                pipeline = retry_initialization(get_pipeline)
            except JobTimeoutException:
                raise
            except Exception:
                logger.error(
                    "Failed to initialize pipeline for design run %s",
                    parsed_run_id,
                )
                _mark_pipeline_initialization_failed(parsed_run_id)
                observation.status = "failed"
                return

            asyncio.run(
                execute_answers(
                    session_scope,
                    pipeline,
                    parsed_run_id,
                    answers,
                )
            )
        except Exception:
            raise
        else:
            _read_design_observation(
                parsed_run_id,
                observation,
                before,
            )


def execute_start_job(run_id: str) -> None:
    from backend.app.db.session import engine

    parsed_run_id = UUID(run_id)

    with acquire_job_lock(engine, parsed_run_id) as acquired:
        if not acquired:
            logger.warning(
                "Ignoring concurrent start for design run %s",
                parsed_run_id,
            )
            return

        _execute_start_job_locked(run_id)


def execute_answers_job(
    run_id: str,
    answers: list[dict[str, Any]],
) -> None:
    from backend.app.db.session import engine

    parsed_run_id = UUID(run_id)

    with acquire_job_lock(engine, parsed_run_id, wait=True):
        _execute_answers_job_locked(run_id, answers)

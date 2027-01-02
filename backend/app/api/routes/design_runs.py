from typing import Any
import os

from backend.app.schemas.design_runs import GapDecisionRequest
from backend.app.pipeline.spec_safety_adapter import ensure_manual_spec_safe
from backend.app.services.design_runs import (
    add_spec_version,
    carried_reference_files,
    existing_skill_names,
)
from backend.app.spec.validator import validate_spec

from backend.app.services.gap_checks import prepare_gap_check
from backend.app.schemas.design_runs import GapCheckResponse
from backend.app.db.models import Skill, SkillVersion
from backend.app.core.session_dependencies import load_browser_session
from backend.app.queues import redis_connection as session_redis
import logging
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from pydantic import TypeAdapter

from backend.app.schemas.common import ErrorResponse, ValidationErrorResponse
from backend.app.core.auth_dependencies import (
    get_current_user,
    unauthorized,
)
from backend.app.core.security import (
    InvalidTokenError,
    decode_access_token,
)
from backend.app.core.authorization import (
    can_access_project,
    require_project_access,
)
from backend.app.db.models import DesignRun, Project, SpecVersion, User
from backend.app.services.usage_limits import enforce_user_quota
from backend.app.pipeline.safety_adapter import (
    ScreeningRejected,
)
from backend.app.db.session import get_db
from backend.app.pipeline.core_adapter import PipelineUnavailable, get_pipeline
from backend.app.pipeline.outcome import DesignPipeline
from backend.app.pipeline.prequeue_analysis import prequeue_analysis
from backend.app.queues import skills_queue
from backend.app.core.config import settings
from backend.app.core.trace_context import capture_trace_context
from backend.app.core.load_test_safety import (
    UnsafeLoadTestEnvironment,
    load_test_metadata,
)

from backend.app.services.queue_failure import handle_queue_failure
from backend.app.schemas.design_runs import (
    DesignRunAnswers,
    DesignRunCreate,
    DesignRunResponse,
    DesignRunStatus,
    ClarifyingQuestion,
    ProgressEvent,
    IssueRecord,
)
from backend.app.services.progress_events import stream_progress
from backend.app.services.safety_blocks import record_safety_block
from backend.app.services.design_runs import (
    session_scope,
    claim_for_answers,
    create_run,
)


logger = logging.getLogger(__name__)

QUEUE_ERROR_MESSAGE = (
    "The design service is temporarily unavailable. Please try again."
)

router = APIRouter(
    prefix="/api/v1",
    tags=["Design Runs"],
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Authentication required",
        },
    },
)


def pipeline_dependency() -> DesignPipeline:
    """Ensure the AI pipeline is available."""
    try:
        return get_pipeline()
    except PipelineUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=QUEUE_ERROR_MESSAGE,
        ) from None


def _response(db: Session, run: DesignRun) -> DesignRunResponse:
    version_number = None

    if run.spec_version_id is not None:
        version = db.get(SpecVersion, run.spec_version_id)
        version_number = version.version_number if version else None

    questions = []

    if run.status == "needs_input" and run.analyzed:
        questions = list(run.analyzed.get("questions", []))

    return DesignRunResponse(
        id=run.id,
        gap_check_enabled=run.gap_check_enabled,
        gap_decision=run.gap_decision,
        project_id=run.project_id,
        status=TypeAdapter(DesignRunStatus).validate_python(run.status),
        step=run.step,
        questions=[ClarifyingQuestion.model_validate(q) for q in questions],
        progress=[ProgressEvent.model_validate(p) for p in (run.progress or [])],
        user_message=run.user_message,
        error_code=run.error_code,
        issues=[IssueRecord.model_validate(i) for i in (run.issues or [])],
        usage=dict(run.usage or {}),
        spec_version_id=run.spec_version_id,
        version_number=version_number,
        created_at=run.created_at,
        updated_at=run.updated_at,
        completed_at=run.completed_at,
    )


def _get_run(
    db: Session,
    run_id: UUID,
    user: User,
) -> DesignRun:
    run = db.get(DesignRun, run_id)

    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Design run not found",
        )

    require_project_access(db, run.project_id, user)

    return run


@router.post(
    "/design-runs",
    response_model=DesignRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        422: {
            "model": ErrorResponse | ValidationErrorResponse,
            "description": "Invalid request or safety rejection",
        },
        404: {"model": ErrorResponse, "description": 'Project not found'},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        429: {
            "model": ErrorResponse,
            "description": "User quota or skill budget exceeded",
            "headers": {
                "Retry-After": {"schema": {"type": "integer"}}
            },
        },
        503: {"model": ErrorResponse, "description": 'Design service unavailable'},
    },
)
def create_design_run(
    payload: DesignRunCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Create a design run and enqueue its execution in RQ."""
    require_project_access(db, payload.project_id, user)

    try:
        safety_metadata = load_test_metadata()
    except UnsafeLoadTestEnvironment:
        raise HTTPException(
            status_code=503,
            detail="Unsafe load testing configuration",
        ) from None

    enforce_user_quota(user.id)
    pipeline = pipeline_dependency()

    try:
        outcome = prequeue_analysis(
            pipeline,
            request_text=payload.request,
            targets=payload.targets,
        )
    except ScreeningRejected as exc:
        # P0-1 (B-01): no run exists yet, so a block's usage and the fact
        # that this user was blocked are kept in the audit row.
        if exc.error_code == "request_blocked":
            record_safety_block(
                db,
                exc,
                user_id=user.id,
                project_id=payload.project_id,
                design_run_id=None,
                stage="analyze",
            )
            db.commit()
        raise

    analyzed = outcome.value

    if analyzed is None:
        raise HTTPException(
            status_code=503,
            detail="Analysis unavailable.",
        )

    waiting = outcome.status == "needs_input"

    run = create_run(
        db,
        payload.project_id,
        payload.request,
        payload.targets,
        initial_usage=outcome.usage,
        safety_conditions=analyzed["safety"]["conditions"],
        analyzed=analyzed,
        gap_check_enabled=payload.gap_check_enabled,
        initial_status=(
            "needs_input" if waiting else
            "awaiting_decision" if payload.gap_check_enabled else
            "queued"
        ),
        initial_step="analyze" if waiting else "design",
    )

    if waiting:
        return _response(db, run)

    if run.gap_check_enabled:
        prepare_gap_check(db, run, pipeline)
        return _response(db, run)


    try:
        skills_queue.enqueue(
            "backend.app.services.design_runs.execute_start_job",
            str(run.id),
            job_id=run.queue_job_id,
            job_timeout=settings.DESIGN_JOB_TIMEOUT_SECONDS,
            meta={
                "trace_context": capture_trace_context(),
                **safety_metadata,
            },
            on_failure=handle_queue_failure,
        )
    except Exception:
        logger.error(
            "Failed to enqueue design run %s",
            run.id,
        )

        now = datetime.now(timezone.utc)

        run.status = "failed"
        run.error_code = "queue_unavailable"
        run.user_message = QUEUE_ERROR_MESSAGE
        run.updated_at = now
        run.completed_at = now

        db.commit()
        db.refresh(run)

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=QUEUE_ERROR_MESSAGE,
        )

    return _response(db, run)


@router.get(
    "/design-runs/{run_id}",
    response_model=DesignRunResponse,
    responses={
        404: {"model": ErrorResponse, "description": 'Design run not found'},
    },
)
def get_design_run(
    run_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    run = _get_run(db, run_id, user)
    db.refresh(run)

    return _response(db, run)


@router.get(
    "/projects/{project_id}/design-runs",
    response_model=list[DesignRunResponse],
    responses={
        404: {"model": ErrorResponse, "description": 'Project not found'},
    },
)
def list_design_runs(
    project_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_project_access(db, project_id, user)

    runs = (
        db.query(DesignRun)
        .filter(DesignRun.project_id == project_id)
        .order_by(DesignRun.created_at.desc(), DesignRun.id)
        .all()
    )

    return [_response(db, run) for run in runs]


@router.post(
    "/design-runs/{run_id}/answers",
    response_model=DesignRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        404: {"model": ErrorResponse, "description": 'Design run not found'},
        409: {"model": ErrorResponse, "description": 'Run is not waiting for answers or already continuing'},
        422: {"model": ErrorResponse | ValidationErrorResponse, "description": "Invalid answers or safety rejection"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        429: {
            "model": ErrorResponse,
            "description": "User quota or skill budget exceeded",
            "headers": {
                "Retry-After": {"schema": {"type": "integer"}}
            },
        },
        503: {"model": ErrorResponse, "description": 'Design service unavailable'},
    },
)
def answer_design_run(
    run_id: UUID,
    payload: DesignRunAnswers,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Submit answers and enqueue continuation of the design run in RQ."""
    run = _get_run(db, run_id, user)

    db.refresh(run, with_for_update=True)

    if run.status != "needs_input":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This run is {run.status}; it is not waiting for answers",
        )

    asked = {
        question["id"]
        for question in (run.analyzed or {}).get("questions", [])
    }

    unknown = sorted(
        {item.question_id for item in payload.answers} - asked
    )

    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Answers to questions that were not asked: {', '.join(unknown)}",
        )

    try:
        safety_metadata = load_test_metadata()
    except UnsafeLoadTestEnvironment:
        raise HTTPException(
            status_code=503,
            detail="Unsafe load testing configuration",
        ) from None

    enforce_user_quota(user.id)
    pipeline = pipeline_dependency()

    previous_analysis = run.analyzed
    previous_conditions = list(run.safety_conditions or [])
    previous_step = run.step
    previous_queue_job_id = run.queue_job_id
    previous_usage = dict(run.usage or {})

    if previous_analysis is None:
        raise HTTPException(503, "Analysis unavailable.")

    answers = [item.model_dump() for item in payload.answers]

    try:
        outcome = prequeue_analysis(
            pipeline,
            request_text=run.request_text,
            targets=run.selected_targets,
            analyzed=previous_analysis,
            answers=answers,
            skill_id=str(run.id),
            spent_usd=float(previous_usage.get("cost_usd", 0)),
        )
    except ScreeningRejected as exc:
        for key in (
            "calls",
            "input_tokens",
            "output_tokens",
            "cost_usd",
        ):
            previous_usage[key] = (
                previous_usage.get(key, 0)
                + exc.usage.get(key, 0)
            )

        run.usage = previous_usage

        if exc.error_code == "request_blocked":
            record_safety_block(
                db,
                exc,
                user_id=user.id,
                project_id=run.project_id,
                design_run_id=run.id,
                stage="clarify",
            )

        db.commit()
        raise

    screening_usage = outcome.usage

    for key in (
        "calls",
        "input_tokens",
        "output_tokens",
        "cost_usd",
    ):
        previous_usage[key] = (
            previous_usage.get(key, 0)
            + screening_usage.get(key, 0)
        )

    run.usage = previous_usage

    updated_analysis = outcome.value

    if updated_analysis is None:
        raise HTTPException(503, "Analysis unavailable.")

    conditions = sorted(
        set(previous_conditions)
        | set(updated_analysis["safety"]["conditions"])
    )

    run.analyzed = {
        **updated_analysis,
        "safety": {
            **updated_analysis["safety"],
            "conditions": conditions,
        },
    }

    run.safety_conditions = conditions
    run.step = "design"

    if run.gap_check_enabled:
        run.status = "awaiting_decision"
        run.queue_job_id = None
        db.commit()
        prepare_gap_check(db, run, pipeline)
        return _response(db, run)


    queue_job_id = str(uuid4())

    if not claim_for_answers(db, run_id, queue_job_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This run is already continuing",
        )

    try:
        skills_queue.enqueue(
            "backend.app.services.design_runs.execute_answers_job",
            str(run_id),
            [],
            job_id=queue_job_id,
            job_timeout=settings.DESIGN_JOB_TIMEOUT_SECONDS,
            meta={
                "trace_context": capture_trace_context(),
                **safety_metadata,
            },
            on_failure=handle_queue_failure,
        )
    except Exception:
        logger.error(
            "Failed to enqueue answers for design run %s",
            run_id,
        )

        run.status = "needs_input"
        run.analyzed = previous_analysis
        run.safety_conditions = previous_conditions
        run.step = previous_step
        run.queue_job_id = previous_queue_job_id
        run.error_code = "queue_unavailable"
        run.user_message = QUEUE_ERROR_MESSAGE
        run.updated_at = datetime.now(timezone.utc)

        db.commit()
        db.refresh(run)

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=QUEUE_ERROR_MESSAGE,
        )

    db.refresh(run)

    return _response(db, run)

@router.get(
    "/design-runs/{run_id}/events",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Design run progress stream",
            "content": {"text/event-stream": {}},
        },
        400: {
            "description": "Invalid Last-Event-ID",
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "detail": {"type": "string"}
                        },
                        "required": ["detail"],
                    }
                }
            },
        },
        404: {"description": "Design run not found"},
    },
)
def design_run_events(
    run_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
    last_event_id: str | None = Header(
        default=None,
        alias="Last-Event-ID",
    ),
):
    """Stream persisted design run progress in chronological order."""

    cursor = 0

    if last_event_id is not None:
        try:
            cursor = int(last_event_id)
            if cursor < 0:
                raise ValueError
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid Last-Event-ID",
            ) from exc

    user_id = user.id
    authorization = request.headers.get("Authorization")

    def token_is_valid() -> bool:
        if authorization is None:
            try:
                session = load_browser_session(request, session_redis)
                return session.user_id == user_id
            except HTTPException:
                return False

        scheme, _, token = authorization.partition(" ")

        if scheme.lower() != "bearer" or not token:
            return False

        try:
            payload = decode_access_token(token)
            return UUID(payload["sub"]) == user_id
        except (InvalidTokenError, ValueError, TypeError, KeyError):
            return False

    if not token_is_valid():
        raise unauthorized()

    def load_snapshot():
        if not token_is_valid():
            return None

        with session_scope() as db:
            run = db.get(DesignRun, run_id)

            if run is None:
                return None

            current_user = db.get(User, user_id)
            project = db.get(Project, run.project_id)

            if (
                current_user is None
                or not current_user.is_active
                or project is None
                or not can_access_project(project, current_user)
            ):
                return None

            return _response(db, run).model_dump(mode="json")

    if load_snapshot() is None:
        raise HTTPException(
            status_code=404,
            detail="Design run not found",
        )

    return StreamingResponse(
        stream_progress(
            load_snapshot,
            request.is_disconnected,
            cursor,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/design-runs/{run_id}/gap-check",
    response_model=GapCheckResponse,
    responses={
        404: {"description": "Design run not found"},
        409: {"description": "Gap check unavailable for this run"},
        503: {"description": "Gap check service unavailable"},
    },
)
def get_gap_check(
    run_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> GapCheckResponse:
    run = _get_run(db, run_id, user)

    if not run.gap_check_enabled:
        raise HTTPException(409, "Gap check is not enabled")

    if run.gap_result is None:
        if run.error_code == "gap_check_unavailable":
            raise HTTPException(503, "Gap check unavailable")
        raise HTTPException(409, "Gap check is not ready")

    result = GapCheckResponse.model_validate(run.gap_result)

    for match in result.matches:
        available = (
            db.query(SkillVersion)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .filter(
                Skill.id == match.skill_id,
                SkillVersion.id == match.version_id,
                Skill.is_public.is_(True),
                Skill.taken_down_at.is_(None),
            )
            .first()
        )
        if available is None:
            raise HTTPException(409, "Gap check result is stale")

        match.version_number = available.version_number
        match.spec = available.spec_data

    return result


def _record_gap_usage(
    run: DesignRun, usage: dict[str, Any]
) -> None:
    combined = dict(run.usage or {})
    for key in (
        "calls",
        "input_tokens",
        "output_tokens",
        "cost_usd",
    ):
        combined[key] = combined.get(key, 0) + usage.get(key, 0)
    run.usage = combined


@router.post(
    "/design-runs/{run_id}/decision",
    response_model=DesignRunResponse,
    status_code=202,
    responses={
        404: {"description": "Design run not found"},
        409: {"description": "Decision not available"},
        422: {"description": "Invalid decision or unsafe spec"},
        429: {"description": "Budget or quota exceeded"},
        503: {"description": "Service unavailable"},
    },
)
def submit_gap_decision(
    run_id: UUID,
    payload: GapDecisionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DesignRunResponse:
    run = _get_run(db, run_id, user)
    db.refresh(run, with_for_update=True)

    if (
        not run.gap_check_enabled
        or run.status != "awaiting_decision"
    ):
        raise HTTPException(409, "Run is not awaiting a decision")

    enforce_user_quota(user.id)

    try:
        safety_metadata = load_test_metadata()
    except UnsafeLoadTestEnvironment:
        raise HTTPException(503, "Unsafe load testing configuration") from None

    decision = payload.model_dump(
        mode="json",
        exclude={"spec"},
        exclude_none=True,
    )

    if payload.action == "generate":
        previous_error = run.error_code
        previous_message = run.user_message
        previous_step = run.step

        run.gap_decision = decision
        run.status = "queued"
        run.step = "design"
        run.error_code = None
        run.user_message = None
        run.queue_job_id = str(uuid4())
        run.updated_at = datetime.now(timezone.utc)

        db.commit()
        db.refresh(run)

        try:
            skills_queue.enqueue(
                "backend.app.services.design_runs.execute_start_job",
                str(run.id),
                job_id=run.queue_job_id,
                job_timeout=settings.DESIGN_JOB_TIMEOUT_SECONDS,
                meta={
                    "trace_context": capture_trace_context(),
                    **safety_metadata,
                },
                on_failure=handle_queue_failure,
            )
        except Exception as exc:
            run.status = "awaiting_decision"
            run.step = previous_step
            run.queue_job_id = None
            run.gap_decision = None
            run.error_code = previous_error
            run.user_message = previous_message
            db.commit()
            raise HTTPException(503, QUEUE_ERROR_MESSAGE) from exc

        return _response(db, run)

    if run.gap_result is None:
        raise HTTPException(409, "No available registry match")

    result = GapCheckResponse.model_validate(run.gap_result)

    if not any(
        item.skill_id == payload.skill_id
        and item.version_id == payload.version_id
        for item in result.matches
    ):
        raise HTTPException(422, "Selected version is not a match")

    source = (
        db.query(SkillVersion)
        .join(Skill, Skill.id == SkillVersion.skill_id)
        .filter(
            Skill.id == payload.skill_id,
            SkillVersion.id == payload.version_id,
            Skill.is_public.is_(True),
            Skill.taken_down_at.is_(None),
        )
        .with_for_update()
        .one_or_none()
    )

    if source is None:
        raise HTTPException(409, "Selected version is no longer available")

    if os.getenv(
        "SKILLFORGE_PIPELINE", "real"
    ).strip().lower() != "real":
        raise HTTPException(503, "Manual spec screening unavailable in fake mode")

    selected_spec = (
        source.spec_data
        if payload.action == "use_existing"
        else payload.spec
    )

    if selected_spec is None:
        raise HTTPException(422, "Missing skill specification")

    validation = validate_spec(selected_spec)

    if not validation.ok or validation.spec is None:
        raise HTTPException(422, "Invalid skill specification")

    normalized = validation.spec.model_dump(mode="json")
    names = existing_skill_names(db, run.project_id)

    if payload.action == "use_existing":
        original_name = normalized["skill"]["name"]
        names = [name for name in names if name != original_name]

    try:
        screening = ensure_manual_spec_safe(
            normalized,
            existing_names=names,
            skill_id=str(run.id),
            spent_usd=float((run.usage or {}).get("cost_usd", 0)),
        )

    except ScreeningRejected as exc:
        _record_gap_usage(run, exc.usage)
        db.commit()
        raise

    _record_gap_usage(run, screening.get("usage", {}))

    version = add_spec_version(
        db,
        run.project_id,
        normalized,
        reference_files=carried_reference_files(db, run.project_id, normalized),
    )

    run.spec_version_id = version.id
    run.gap_decision = decision
    run.status = "completed"
    run.step = "gap_check"
    run.error_code = None
    run.user_message = None
    run.updated_at = datetime.now(timezone.utc)
    run.completed_at = run.updated_at

    db.commit()
    db.refresh(run)

    return _response(db, run)

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.app.schemas.common import ErrorResponse
from backend.app.db.models import EvaluationRun, EvaluationScore
from backend.app.core.auth_dependencies import require_admin
from backend.app.db.session import get_db
from backend.app.schemas.scorecard import (
    ScorecardCreate,
    ScorecardListResponse,
    ScorecardMetricResponse,
    ScorecardResponse,
)

router = APIRouter(
    prefix="/api/v1/benchmark",
    tags=["Benchmark Scorecards"],
    dependencies=[Depends(require_admin)],
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Authentication required",
        },
        403: {
            "model": ErrorResponse,
            "description": "Admin access required",
        },
    },
)


def build_scorecard_response(run, scores):
    return ScorecardResponse(
        run_id=run.id,
        task_id=run.task_id,
        spec_version_id=run.spec_version_id,
        repository_id=run.repository_id,
        platform=run.platform,
        status=run.status,
        created_at=run.created_at,
        metrics=[
            ScorecardMetricResponse.model_validate(score)
            for score in scores
        ],
    )


@router.post(
    "/runs/{run_id}/scorecard",
    response_model=ScorecardResponse,
    status_code=status.HTTP_200_OK,
    responses={
        404: {"model": ErrorResponse, "description": 'Benchmark run not found'},
    },
)
def create_or_update_scorecard(
    run_id: UUID,
    payload: ScorecardCreate,
    db: Session = Depends(get_db),
):
    run = db.get(EvaluationRun, run_id)

    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Benchmark run not found.",
        )

    try:
        values = [
            {
                "run_id": run_id,
                "metric_name": metric.metric_name,
                "metric_value": metric.metric_value,
                "details": metric.details,
            }
            for metric in payload.metrics
        ]

        statement = insert(EvaluationScore).values(values)

        statement = statement.on_conflict_do_update(
            index_elements=[
                EvaluationScore.run_id,
                EvaluationScore.metric_name,
            ],
            set_={
                "metric_value": statement.excluded.metric_value,
                "details": statement.excluded.details,
            },
        )

        db.execute(statement)
        db.commit()

    except Exception:
        db.rollback()
        raise

    saved_scores = (
        db.query(EvaluationScore)
        .filter(EvaluationScore.run_id == run_id)
        .order_by(EvaluationScore.metric_name.asc())
        .all()
    )

    return build_scorecard_response(run, saved_scores)


@router.get(
    "/runs/{run_id}/scorecard",
    response_model=ScorecardResponse,
    responses={
        404: {"model": ErrorResponse, "description": 'Benchmark run not found'},
    },
)
def get_scorecard(
    run_id: UUID,
    db: Session = Depends(get_db),
):
    run = db.get(EvaluationRun, run_id)

    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Benchmark run not found.",
        )

    scores = (
        db.query(EvaluationScore)
        .filter(EvaluationScore.run_id == run_id)
        .order_by(EvaluationScore.metric_name.asc())
        .all()
    )

    return build_scorecard_response(run, scores)


@router.get(
    "/scorecards",
    response_model=ScorecardListResponse,
)
def list_scorecards(
    spec_version_id: UUID | None = None,
    task_id: UUID | None = None,
    repo_id: UUID | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    query = (
        db.query(EvaluationRun)
        .join(
            EvaluationScore,
            EvaluationScore.run_id == EvaluationRun.id,
        )
    )

    if spec_version_id is not None:
        query = query.filter(
            EvaluationRun.spec_version_id == spec_version_id
        )

    if task_id is not None:
        query = query.filter(
            EvaluationRun.task_id == task_id
        )

    if repo_id is not None:
        query = query.filter(
            EvaluationRun.repository_id == repo_id
        )

    total = (
        query.order_by(None)
        .with_entities(func.count(func.distinct(EvaluationRun.id)))
        .scalar()
    )

    runs = (
        query
        .distinct()
        .order_by(
            EvaluationRun.created_at.desc(),
            EvaluationRun.id.desc(),
        )
        .offset(offset)
        .limit(limit)
        .all()
    )

    run_ids = [run.id for run in runs]

    scores = (
        db.query(EvaluationScore)
        .filter(EvaluationScore.run_id.in_(run_ids))
        .order_by(
            EvaluationScore.run_id,
            EvaluationScore.metric_name,
        )
        .all()
        if run_ids
        else []
    )

    scores_by_run: dict[UUID, list[EvaluationScore]] = {}

    for score in scores:
        scores_by_run.setdefault(score.run_id, []).append(score)

    items = [
        build_scorecard_response(
            run,
            scores_by_run.get(run.id, []),
        )
        for run in runs
    ]

    return ScorecardListResponse(
        items=items,
        total=total or 0,
        limit=limit,
        offset=offset,
    )

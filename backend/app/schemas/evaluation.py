from backend.app.schemas.benchmark import (
    BenchmarkRunCreate,
    BenchmarkRunResponse,
)


class EvaluationRunCreate(BenchmarkRunCreate):
    """Request to start a skill evaluation."""


class EvaluationRunResponse(BenchmarkRunResponse):
    """Evaluation run status and results."""

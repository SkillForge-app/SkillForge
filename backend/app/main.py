from backend.app.api.routes.ratings import router as ratings_router
from backend.app.api.routes.registry import router as registry_router
from fastapi import FastAPI
from pydantic import BaseModel
from starlette.middleware.sessions import SessionMiddleware

from backend.app.api.routes.repositories import router as repositories_router
from backend.app.api.routes.projects import router as projects_router
from backend.app.api.routes.spec_versions import router as spec_versions_router
from backend.app.api.routes.runs import router as runs_router
from backend.app.api.routes.design_runs import router as design_runs_router
from backend.app.api.routes.benchmark import router as benchmark_router
from backend.app.api.routes.scorecards import router as scorecards_router
from backend.app.api.routes.auth import router as auth_router

from backend.app.api.routes.skill_requests import router as skill_requests_router
from backend.app.core.config import settings
from backend.app.core.logging_config import setup_logging


class HomeResponse(BaseModel):
    message: str


class HealthResponse(BaseModel):
    status: str
    version: str


logger = setup_logging()

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
)


if settings.SESSION_SECRET_KEY:
    if len(settings.SESSION_SECRET_KEY.encode("utf-8")) < 32:
        raise RuntimeError(
            "SESSION_SECRET_KEY must contain at least 32 bytes"
        )

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.SESSION_SECRET_KEY,
        session_cookie="skillforge_session",
        max_age=600,
        same_site="lax",
        https_only=not settings.DEBUG,
    )


@app.get(
    "/",
    response_model=HomeResponse,
    tags=["System"],
    summary="API Welcome",
)
def home() -> HomeResponse:
    logger.info("Home endpoint accessed")

    return HomeResponse(
        message=f"Welcome to {settings.APP_NAME}"
    )


@app.get(
    "/health",
    response_model=HealthResponse,
    tags=["System"],
    summary="Health Check",
)
def health_check() -> HealthResponse:
    logger.info("Health check requested")

    return HealthResponse(
        status="healthy",
        version=settings.APP_VERSION,
    )


app.include_router(projects_router)
app.include_router(spec_versions_router)
app.include_router(repositories_router)
app.include_router(runs_router)
app.include_router(design_runs_router)
app.include_router(benchmark_router)
app.include_router(scorecards_router)
app.include_router(auth_router)
app.include_router(skill_requests_router)

app.include_router(registry_router)

app.include_router(ratings_router)

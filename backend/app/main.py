from collections.abc import Awaitable, Callable

from backend.app.api.coded_errors import (
    CodedHTTPException,
    coded_http_exception_handler,
)
from backend.app.api.routes.admin import router as admin_router
from backend.app.api.routes.auth import router as auth_router
from backend.app.api.routes.benchmark import router as benchmark_router
from backend.app.api.routes.design_runs import router as design_runs_router
from backend.app.api.routes.evaluations import router as evaluations_router
from backend.app.api.routes.optimizations import router as optimizations_router
from backend.app.api.routes.projects import router as projects_router
from backend.app.api.routes.ratings import router as ratings_router
from backend.app.api.routes.registry import router as registry_router
from backend.app.api.routes.repositories import router as repositories_router
from backend.app.api.routes.runs import router as runs_router
from backend.app.api.routes.scorecards import router as scorecards_router
from backend.app.api.routes.skill_requests import router as skill_requests_router
from backend.app.api.routes.spec_versions import router as spec_versions_router
from backend.app.api.safety_errors import screening_rejected_handler
from backend.app.core.api_metrics import metrics_response
from backend.app.core.config import settings
from backend.app.core.logging_config import setup_logging
from backend.app.core.observability_middleware import observe_request
from backend.app.core.readiness import check_readiness
from backend.app.pipeline.safety_adapter import ScreeningRejected
from fastapi import FastAPI, Request
from pydantic import BaseModel
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import JSONResponse, Response


class HomeResponse(BaseModel):
    message: str


class HealthResponse(BaseModel):
    status: str
    version: str


logger = setup_logging()

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    openapi_url="/openapi.json" if settings.DEBUG else None,
)

# P0-1: safety rejections get {"detail", "error_code", "category"}.
app.add_exception_handler(ScreeningRejected, screening_rejected_handler)
# P1-1, P2-6: rate limits, account and project deletes get {"detail", "error_code"}.
app.add_exception_handler(CodedHTTPException, coded_http_exception_handler)


DOCS_PATHS = {
    "/docs",
    "/docs/oauth2-redirect",
    "/redoc",
    "/openapi.json",
}


@app.middleware("http")
async def security_headers(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    response = await call_next(request)

    headers = response.headers

    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Referrer-Policy", "no-referrer")
    headers.setdefault(
        "Cross-Origin-Resource-Policy",
        "same-origin",
    )

    if request.url.path not in DOCS_PATHS or not settings.DEBUG:
        headers.setdefault(
            "Content-Security-Policy",
            "default-src 'none'; frame-ancestors 'none'",
        )

    if (
        request.url.path.startswith("/api/v1/auth")
        or "authorization" in request.headers
    ):
        if response.headers.get(
            "Content-Type", ""
        ).startswith("text/event-stream"):
            headers["Cache-Control"] = "no-store, no-transform"
        else:
            headers["Cache-Control"] = "no-store"

    return response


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


@app.get("/ready", include_in_schema=False)
def readiness_check() -> JSONResponse:
    checks = check_readiness()
    ready = all(checks.values())

    return JSONResponse(
        status_code=200 if ready else 503,
        content={
            "status": "ready" if ready else "not_ready",
        },
        headers={"Cache-Control": "no-store"},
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


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics() -> Response:
    return metrics_response()


app.middleware("http")(observe_request)

app.include_router(registry_router)

app.include_router(ratings_router)

app.include_router(evaluations_router)

app.include_router(optimizations_router)

app.include_router(admin_router)


@app.get("/internal/load-test-safety", include_in_schema=False)
def load_test_safety_status():
    from fastapi import HTTPException

    from backend.app.core.load_test_safety import (
        fake_ai_enabled,
        load_test_enabled,
    )

    if not load_test_enabled() or not fake_ai_enabled():
        raise HTTPException(status_code=404, detail="Not found")

    return {"load_test": True, "fake_ai": True}


@app.middleware("http")
async def guard_load_test_requests(request, call_next):
    from backend.app.core.load_test_safety import (
        fake_ai_enabled,
        load_test_enabled,
    )

    if "x-skillforge-load-test" in request.headers:
        if not load_test_enabled() or not fake_ai_enabled():
            return JSONResponse(
                status_code=503,
                content={"detail": "Unsafe load testing configuration"},
            )

    return await call_next(request)
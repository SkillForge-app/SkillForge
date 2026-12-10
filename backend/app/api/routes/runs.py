from backend.app.schemas.safety import SafetyErrorResponse
import re
from datetime import datetime, timezone
from typing import Literal, cast
from uuid import UUID

from backend.app.pipeline.spec_safety_adapter import ensure_manual_spec_safe

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from backend.app.schemas.common import ErrorResponse, ValidationErrorResponse
from backend.app.core.config import settings
from backend.app.core.trace_context import capture_trace_context
from backend.app.core.auth_dependencies import (
    get_current_user,
    require_admin,
)
from backend.app.core.authorization import require_project_access

from datetime import timedelta

from backend.app.schemas.packages import PackageDownloadResponse
from backend.app.services.package_service import get_package
from backend.app.services.moderation_blocklist import (
    ensure_spec_not_blocked,
    ensure_package_not_blocked,
    lock_moderation_transaction,
)
from backend.app.services.package_storage import (
    DOWNLOAD_TTL_SECONDS,
    PackageStorage,
)

from backend.app.db.session import get_db
from backend.app.db.models import SpecVersion, Compilation, Job, Artifact, User
from backend.app.schemas.runs import RunCreate, RunResponse, RunResultCreate
from backend.app.services.artifact_download import (
    ArtifactFilesError,
    collect_files,
)
from backend.app.services.package_builder import (
    PackageBuildError,
    build_package,
)



from backend.app.schemas.package_preview import (
    InstallationResponse,
    PackagePreviewResponse,
)
from backend.app.services.package_preview import (
    build_installation,
    build_preview,
)
from backend.app.services.package_builder import BuiltPackage

router = APIRouter(
    prefix="/api/v1/runs",
    tags=["Runs"],
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Authentication required",
        },
    },
)


def to_run_response(compilation: Compilation) -> RunResponse:
    return RunResponse(
        id=compilation.id,
        project_id=compilation.project_id,
        spec_version_id=compilation.spec_version_id,
        target_platform=compilation.target_platform,
        status=cast(
            Literal["pending", "running", "completed", "failed"],
            compilation.status,
        ),
    )


@router.post(
    "",
    response_model=RunResponse,
    status_code=status.HTTP_201_CREATED,
    responses={

        404: {
            "model": ErrorResponse,
            "description": "Project or spec version not found",
        },
        409: {
            "model": ErrorResponse,
            "description": "Skill content is under moderation",
        },
        422: {
            "model": SafetyErrorResponse | ValidationErrorResponse,
            "description": "Invalid request, invalid spec or safety rejection",
        },
        429: {
            "model": SafetyErrorResponse,
            "description": "Skill budget exceeded",
        },
        503: {
            "model": SafetyErrorResponse,
            "description": "Safety provider unavailable or deadline exceeded",
        },
    },
)
def create_run(
    payload: RunCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> RunResponse:
    require_project_access(db, payload.project_id, user)

    spec_version = db.query(SpecVersion).filter(
        SpecVersion.id == payload.spec_version_id,
        SpecVersion.project_id == payload.project_id,
    ).first()

    if spec_version is None:
        raise HTTPException(status_code=404, detail="Agent version not found")

    ensure_spec_not_blocked(db, spec_version.spec_data)

    screening = ensure_manual_spec_safe(spec_version.spec_data)

    lock_moderation_transaction(db)
    ensure_spec_not_blocked(db, spec_version.spec_data)

    compilation = Compilation(
        project_id=payload.project_id,
        spec_version_id=payload.spec_version_id,
        target_platform=payload.target_platform,
        status="pending",
    )

    try:
        db.add(compilation)
        db.flush()

        job = Job(
            safety_conditions=screening["conditions"],
            screening_usage=screening["usage"],
            compilation_id=compilation.id,
            job_type="compiler_run",
            status="queued",
            attempts=0,
            trace_context=capture_trace_context(),
        )

        db.add(job)
        db.commit()
        db.refresh(compilation)

        return to_run_response(compilation)

    except Exception:
        db.rollback()
        raise


@router.get(
    "/{run_id}",
    response_model=RunResponse,
    responses={
        404: {
            "model": ErrorResponse,
            "description": "Run not found",
        },
    },
)
def get_run(
    run_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> RunResponse:
    compilation = db.query(Compilation).filter(
        Compilation.id == run_id
    ).first()

    if compilation is None:
        raise HTTPException(status_code=404, detail="Run not found")

    require_project_access(db, compilation.project_id, user)

    return to_run_response(compilation)


@router.post(
    "/{run_id}/result",
    response_model=RunResponse,
    responses={
        404: {
            "model": ErrorResponse,
            "description": "Run not found",
        },
        409: {
            "model": ErrorResponse,
            "description": "Invalid run status transition",
        },
    },
)
def submit_run_result(
    run_id: UUID,
    payload: RunResultCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
) -> RunResponse:
    try:
        # Lock jobs before the compilation, matching worker lock order.
        jobs = (
            db.query(Job)
            .filter(Job.compilation_id == run_id)
            .order_by(Job.id)
            .with_for_update()
            .all()
        )

        compilation = (
            db.query(Compilation)
            .filter(Compilation.id == run_id)
            .with_for_update()
            .first()
        )

        if compilation is None:
            raise HTTPException(
                status_code=404,
                detail="Run not found",
            )

        require_project_access(db, compilation.project_id, user)

        if compilation.status not in ("pending", "running"):
            raise HTTPException(
                status_code=409,
                detail="Invalid run status transition",
            )

        if compilation.status == "running" or any(
            job.status == "running" or job.attempts > 0
            for job in jobs
        ):
            raise HTTPException(
                status_code=409,
                detail="Run is managed by the background worker",
            )

        now = datetime.now(timezone.utc)

        compilation.status = payload.status
        compilation.error_message = payload.error
        compilation.completed_at = now

        for job in jobs:
            job.status = payload.status

            if job.started_at is None:
                job.started_at = now

            job.completed_at = now
            job.error_message = payload.error
            job.next_attempt_at = None

        for name, value in payload.artifacts.items():
            artifact = Artifact(
                compilation_id=compilation.id,
                file_path=name,
                file_type="file",
                storage_url=value,
            )

            db.add(artifact)

        db.commit()
        db.refresh(compilation)

        return to_run_response(compilation)

    except Exception:
        db.rollback()
        raise



def _load_run_package(
    run_id: UUID,
    db: Session,
    user: User,
) -> tuple[Compilation, dict[str, bytes], BuiltPackage]:
    compilation = db.query(Compilation).filter(
        Compilation.id == run_id
    ).first()

    if compilation is None:
        raise HTTPException(status_code=404, detail="Run not found")

    require_project_access(db, compilation.project_id, user)

    if compilation.status != "completed":
        raise HTTPException(
            status_code=409,
            detail=f"Run is {compilation.status}; there are no files to download",
        )

    lock_moderation_transaction(db)

    stored_spec = db.get(
        SpecVersion,
        compilation.spec_version_id,
    )

    if stored_spec is None:
        raise HTTPException(
            status_code=409,
            detail="Spec version unavailable",
        )

    ensure_spec_not_blocked(db, stored_spec.spec_data)


    artifacts = db.query(Artifact).filter(
        Artifact.compilation_id == compilation.id
    ).all()

    try:
        files = collect_files(
            artifacts,
            settings.ARTIFACTS_DIR,
            compilation.id,
        )

    except ArtifactFilesError:
        raise HTTPException(
            status_code=409,
            detail="Artifact files are unavailable",
        ) from None

    if not files:
        raise HTTPException(
            status_code=404,
            detail="This run has no downloadable files",
        )


    try:
        package = build_package(files)
    except PackageBuildError:
        raise HTTPException(
            status_code=409,
            detail="Artifact files are unavailable",
        ) from None

    ensure_package_not_blocked(db, package.checksum)

    stored_package = get_package(db, compilation.id)
    if stored_package is not None:
        if stored_package.checksum != package.checksum:
            raise HTTPException(
                status_code=409,
                detail="Package checksum mismatch",
            )

    return compilation, files, package


@router.get(
    "/{run_id}/download",
    response_class=Response,
    responses={
        200: {
            "description": "Compiled skill ZIP archive",
            "content": {
                "application/zip": {
                    "schema": {
                        "type": "string",
                        "format": "binary",
                    },
                },
            },
            "headers": {
                "Content-Disposition": {
                    "description": "Attachment filename",
                    "schema": {
                        "type": "string",
                    },
                },
            },
        },
        404: {
            "model": ErrorResponse,
            "description": "Run or downloadable files not found",
        },
        409: {
            "model": ErrorResponse,
            "description": "Run not completed or artifact files unavailable",
        },
    },
)
def download_run_files(
    run_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:

    compilation, _, package = _load_run_package(run_id, db, user)

    spec_version = db.get(
        SpecVersion,
        compilation.spec_version_id,
    )

    skill_name = (
        str((spec_version.spec_data or {}).get("skill", {}).get("name", ""))
        if spec_version
        else ""
    )

    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", skill_name):
        skill_name = "skill"

    filename = f"{skill_name}-{compilation.target_platform}.zip"

    return Response(
        content=package.data,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )



@router.post(
    "/{run_id}/download-link",
    response_model=PackageDownloadResponse,
    responses={
        401: {"description": "Authentication required"},
        404: {"description": "Run or package not found"},
        409: {"description": "Run is not completed"},
        503: {"description": "Package storage unavailable"},
    },
)
def create_package_download_link(
    run_id: UUID,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> PackageDownloadResponse:
    compilation = db.get(Compilation, run_id)

    if compilation is None:
        raise HTTPException(
            status_code=404,
            detail="Run not found",
        )

    require_project_access(db, compilation.project_id, user)

    if compilation.status != "completed":
        raise HTTPException(
            status_code=409,
            detail="Run is not completed",
        )

    lock_moderation_transaction(db)

    stored_spec = db.get(
        SpecVersion,
        compilation.spec_version_id,
    )

    if stored_spec is None:
        raise HTTPException(
            status_code=409,
            detail="Spec version unavailable",
        )

    ensure_spec_not_blocked(db, stored_spec.spec_data)


    package = get_package(db, run_id)

    if package is None:
        raise HTTPException(
            status_code=404,
            detail="Package not available in object storage",
        )

    ensure_package_not_blocked(db, package.checksum)

    try:
        storage = PackageStorage.from_env()
        issued_at = datetime.now(timezone.utc)
        url = storage.download_url(package.object_key)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Package storage unavailable",
        ) from exc

    response.headers["Cache-Control"] = "no-store"

    return PackageDownloadResponse(
        package_id=package.id,
        compilation_id=run_id,
        download_url=url,
        checksum=package.checksum,
        size_bytes=package.size_bytes,
        file_count=package.file_count,
        expires_in=DOWNLOAD_TTL_SECONDS,
        expires_at=issued_at + timedelta(
            seconds=DOWNLOAD_TTL_SECONDS
        ),
    )


@router.get(
    "/{run_id}/files",
    response_model=PackagePreviewResponse,
    responses={
        404: {"description": "Run or files not found"},
        409: {"description": "Package unavailable or blocked"},
    },
)
def get_run_preview(
    run_id: UUID,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> PackagePreviewResponse:
    compilation, files, package = _load_run_package(
        run_id, db, user
    )
    response.headers["Cache-Control"] = "no-store"
    return build_preview(
        compilation.id,
        compilation.target_platform,
        package.checksum,
        files,
    )


@router.get(
    "/{run_id}/installation",
    response_model=InstallationResponse,
    responses={
        404: {"description": "Run or files not found"},
        409: {"description": "Installation guidance unavailable"},
    },
)
def get_run_installation(
    run_id: UUID,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> InstallationResponse:
    compilation, files, _ = _load_run_package(
        run_id, db, user
    )
    try:
        result = build_installation(
            compilation.id,
            compilation.target_platform,
            files,
        )
    except ValueError:
        raise HTTPException(
            status_code=409,
            detail="Installation guidance unavailable",
        ) from None

    response.headers["Cache-Control"] = "no-store"
    return result

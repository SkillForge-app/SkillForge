import hashlib
import mimetypes
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

from botocore.exceptions import (
    ClientError,
    ConnectionError as S3ConnectionError,
    HTTPClientError,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from collections.abc import Callable
from backend.app.compiler.base_compiler import BaseCompiler
from backend.app.compiler.compilers.claude_compiler import ClaudeCompiler
from backend.app.compiler.compilers.codex_compiler import CodexCompiler
from backend.app.compiler.compilers.chatgpt_compiler import ChatGPTCompiler
from backend.app.compiler.compilers.generic_compiler import GenericMarkdownCompiler
from backend.app.services.job_safety import ensure_job_safe
from backend.app.core.config import settings


from backend.app.services.package_service import persist_package
from backend.app.services.package_storage import PackageStorage

from backend.app.db.models import Artifact, Compilation, Job, SpecVersion
from backend.app.services.output_cleanup import cleanup_compilation_output
from backend.app.services.retry_policy import (
    get_retry_delay,
    should_retry,
    validate_job_settings,
)


COMPILERS: dict[str, Callable[[], BaseCompiler]] = {
    "claude_code": ClaudeCompiler,
    "codex": CodexCompiler,
    "chatgpt": ChatGPTCompiler,
    "generic": GenericMarkdownCompiler,
}


def _safe_output_path(base_dir: Path, filename: str) -> Path:
    relative_path = Path(filename)

    if relative_path.is_absolute() or ".." in relative_path.parts:
        raise ValueError(f"Unsafe compiler output path: {filename}")

    output_path = (base_dir / relative_path).resolve()

    if not output_path.is_relative_to(base_dir.resolve()):
        raise ValueError(f"Unsafe compiler output path: {filename}")

    return output_path


def _write_generated_files(
    base_dir: Path,
    generated_files: dict[str, str],
) -> None:
    """Write generated files safely and deterministically."""

    for filename in sorted(generated_files):
        content = generated_files[filename]

        if not isinstance(filename, str) or not isinstance(content, str):
            raise ValueError("Compiler returned an invalid output file.")

        output_path = _safe_output_path(base_dir, filename)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(content.encode("utf-8"))


def _is_retryable_error(exc: Exception) -> bool:
    """Identify temporary errors that can safely be retried."""

    return isinstance(
        exc,
        (
            TimeoutError,
            ConnectionError,
        ),
    )


def compile_job(db: Session, job_id: UUID) -> None:
    """Compile a claimed job and persist its generated artifacts.

    Temporary failures are retried according to the configured
    retry policy. Permanent failures are marked as failed.
    """

    validate_job_settings()

    job = db.get(Job, job_id)

    if job is None or job.status != "running":
        raise ValueError("Job must exist and be in running state.")

    compilation = db.get(Compilation, job.compilation_id)

    if compilation is None:
        raise ValueError("Associated compilation was not found.")

    compilation_id = compilation.id

    artifacts_root = Path(settings.ARTIFACTS_DIR).resolve()

    compilation_dir = artifacts_root / str(compilation_id)

    workspace_dir = (
        artifacts_root / "workspaces" / str(compilation_id)
    )

    try:
        spec_version = db.get(
            SpecVersion,
            compilation.spec_version_id,
        )

        if spec_version is None:
            raise ValueError(
                "Associated spec version was not found."
            )

        ensure_job_safe(
            db,
            spec_version.spec_data,
            job.safety_conditions,
            job.screening_usage,
        )

        compiler_class = COMPILERS.get(
            compilation.target_platform
        )

        if compiler_class is None:
            raise ValueError(
                f"Unsupported target platform: "
                f"{compilation.target_platform}"
            )

        generated_files = compiler_class().compile(
            spec_version.spec_data,
            descriptions=spec_version.descriptions,
            reference_files=spec_version.reference_files,
        )

        if not generated_files:
            raise ValueError(
                "Compiler returned no output files."
            )

        # Validate all generated files before writing anything.
        for filename, content in generated_files.items():
            if not isinstance(filename, str) or not isinstance(content, str):
                raise ValueError(
                    "Compiler returned an invalid output file."
                )

            _safe_output_path(compilation_dir, filename)
            _safe_output_path(workspace_dir, filename)

        artifacts_root.mkdir(
            parents=True,
            exist_ok=True,
        )

        # Remove previous output safely.
        cleanup_compilation_output(compilation_id)

        # Write identical artifacts and workspace files.
        _write_generated_files(
            compilation_dir,
            generated_files,
        )

        _write_generated_files(
            workspace_dir,
            generated_files,
        )

        existing_artifacts = db.execute(
            select(Artifact).where(
                Artifact.compilation_id == compilation_id
            )
        ).scalars().all()

        artifacts_by_path = {
            artifact.file_path: artifact
            for artifact in existing_artifacts
        }

        # Remove records for files no longer generated.
        for filename, stale_artifact in artifacts_by_path.items():
            if filename not in generated_files:
                db.delete(stale_artifact)

        # Create or update artifact records.
        for filename in sorted(generated_files):
            content = generated_files[filename]

            output_path = _safe_output_path(
                compilation_dir,
                filename,
            )

            relative_path = output_path.relative_to(
                artifacts_root
            ).as_posix()

            artifact = artifacts_by_path.get(filename)

            if artifact is None:
                artifact = Artifact(
                    compilation_id=compilation_id,
                    file_path=filename,
                )

                db.add(artifact)

            content_bytes = content.encode("utf-8")

            artifact.file_type = (
                mimetypes.guess_type(filename)[0]
                or "application/octet-stream"
            )

            artifact.content_hash = hashlib.sha256(
                content_bytes
            ).hexdigest()

            artifact.storage_url = relative_path

        now = datetime.now(timezone.utc)


        if settings.PACKAGE_STORAGE_ENABLED:
            try:
                persist_package(
                    db=db,
                    compilation_id=compilation.id,
                    project_id=compilation.project_id,
                    files={
                        name: content.encode("utf-8")
                        for name, content in generated_files.items()
                    },
                    storage=PackageStorage.from_env(),
                )

            except (
                TimeoutError,
                ConnectionError,
                S3ConnectionError,
                HTTPClientError,
            ):
                raise ConnectionError(
                    "Package storage temporarily unavailable"
                ) from None
            except ClientError as exc:
                status = exc.response.get(
                    "ResponseMetadata", {}
                ).get("HTTPStatusCode")
                code = exc.response.get("Error", {}).get("Code")

                if status in {429, 500, 502, 503, 504} or code in {
                    "SlowDown",
                    "RequestTimeout",
                    "ServiceUnavailable",
                    "InternalError",
                    "Throttling",
                    "ThrottlingException",
                }:
                    raise ConnectionError(
                        "Package storage temporarily unavailable"
                    ) from None

                raise RuntimeError(
                    "Package creation or storage failed"
                ) from None
            except Exception:
                raise RuntimeError(
                    "Package creation or storage failed"
                ) from None

        job.status = "completed"
        job.error_message = None
        job.completed_at = now
        job.next_attempt_at = None

        compilation.status = "completed"
        compilation.error_message = None
        compilation.completed_at = now

        db.commit()

    except Exception as exc:
        db.rollback()

        if isinstance(exc, TimeoutError):
            error_message = "Compilation execution exceeded its time limit."
        elif isinstance(exc, ConnectionError):
            error_message = "Compilation dependency temporarily unavailable."
            if str(exc) == "Package storage temporarily unavailable":
                error_message = "Package storage temporarily unavailable"
        elif (
            isinstance(exc, RuntimeError)
            and str(exc) == "Package creation or storage failed"
        ):
            error_message = "Package creation or storage failed"
        else:
            error_message = "Compilation execution failed unexpectedly."

        cleanup_failed = False

        # Remove incomplete output safely.
        try:
            cleanup_compilation_output(compilation_id)

        except (OSError, ValueError):
            cleanup_failed = True
            error_message += "; Output cleanup failed."

        job = db.get(Job, job_id)

        compilation = db.get(
            Compilation,
            compilation_id,
        )

        now = datetime.now(timezone.utc)

        if job is None or compilation is None:
            db.rollback()
            raise RuntimeError(
                "Could not restore job or compilation state."
            ) from exc

        # Retry only temporary errors within the attempt limit.
        retry_allowed = (
            not cleanup_failed
            and _is_retryable_error(exc)
            and should_retry(job.attempts)
        )

        if retry_allowed:
            retry_delay = get_retry_delay(job.attempts)

            job.status = "queued"
            job.error_message = error_message
            job.completed_at = None

            job.next_attempt_at = (
                now + timedelta(seconds=retry_delay)
            )

            compilation.status = "pending"
            compilation.error_message = error_message
            compilation.completed_at = None

        else:
            # Permanent failure or exhausted retry attempts.
            job.status = "failed"
            job.error_message = error_message
            job.completed_at = now
            job.next_attempt_at = None

            compilation.status = "failed"
            compilation.error_message = error_message
            compilation.completed_at = now

        db.commit()
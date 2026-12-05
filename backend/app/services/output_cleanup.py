import shutil
from pathlib import Path
from uuid import UUID

from backend.app.core.config import settings


def cleanup_compilation_output(
    compilation_id: UUID,
) -> None:
    """Remove incomplete output belonging to one compilation."""

    artifacts_root = Path(
        settings.ARTIFACTS_DIR
    ).resolve()

    output_dirs = (
        artifacts_root / str(compilation_id),
        artifacts_root / "workspaces" / str(compilation_id),
    )

    # Validate all paths before deleting anything.
    for output_dir in output_dirs:
        if (
            output_dir.is_symlink()
            or output_dir.resolve() != output_dir
            or not output_dir.resolve().is_relative_to(
                artifacts_root
            )
        ):
            raise ValueError(
                f"Unsafe cleanup path: {output_dir}"
            )

    for output_dir in output_dirs:
        if output_dir.exists():
            shutil.rmtree(output_dir)
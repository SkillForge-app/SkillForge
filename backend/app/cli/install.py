"""BE-15: Safely install a compiled skill package."""

import stat
from pathlib import PurePosixPath

from backend.app.compiler.package_validator import validate_package
from backend.app.compiler.native_skill import SKILL_DIRECTORIES
from backend.app.compiler.schema_loader import load_platform_schema
from pathlib import Path
from zipfile import ZipFile

from backend.app.services.package_builder import (
    MAX_PACKAGE_BYTES,
    build_package,
)


def validate_install_package(files: dict[str, bytes]) -> None:
    decoded = {
        name: content.decode("utf-8")
        for name, content in files.items()
    }

    platforms = [
        platform
        for platform in ("claude_code", "codex", "chatgpt", "generic")
        if load_platform_schema(platform).instruction_file in files
    ]

    if len(platforms) != 1:
        raise ValueError("Package must target exactly one platform")

    platform = platforms[0]

    validate_package(decoded, platform)

    schema = load_platform_schema(platform)

    required = {
        schema.instruction_file,
        schema.config_file,
    }

    if platform in {"chatgpt", "generic"}:
        if set(decoded) != required:
            raise ValueError("Unexpected portable package files")
        return

    directory = SKILL_DIRECTORIES[platform]

    skill_file = next(
        name for name in decoded
        if name.startswith(f"{directory}/")
        and name.endswith("/SKILL.md")
    )

    skill_root = PurePosixPath(skill_file).parent

    for name in decoded:
        if name in required:
            continue

        path = PurePosixPath(name)

        if (
            path.is_relative_to(skill_root)
            and path.suffix.lower() == ".md"
            and not any(
                part.startswith(".")
                for part in path.relative_to(skill_root).parts
            )
        ):
            continue

        if platform == "claude_code":
            if (
                len(path.parts) == 3
                and path.parts[:2] in {
                    (".claude", "agents"),
                    (".claude", "commands"),
                    (".claude", "rules"),
                }
                and path.suffix == ".md"
            ):
                continue

        raise ValueError(f"Unexpected package file: {name}")


def install_skill(
    package: Path,
    destination: Path,
) -> list[Path]:

    if not destination.is_dir():
        raise ValueError("Destination project must exist")

    root = destination.resolve()
    files: dict[str, bytes] = {}
    seen: set[str] = set()

    if package.stat().st_size > MAX_PACKAGE_BYTES:
        raise ValueError("Package exceeds size limit")

    with ZipFile(package) as archive:
        entries = archive.infolist()

        if len(entries) > 1000:
            raise ValueError("Too many package entries")

        total_size = sum(
            entry.file_size for entry in entries
        )

        if total_size > MAX_PACKAGE_BYTES:
            raise ValueError("Package exceeds size limit")

        for entry in entries:
            mode = entry.external_attr >> 16

            if stat.S_ISLNK(mode):
                raise ValueError("Symbolic links are forbidden")

            if entry.is_dir():
                continue

            name = entry.filename
            normalized = name.casefold()

            if normalized in seen:
                raise ValueError("Duplicate package path")

            seen.add(normalized)
            files[name] = archive.read(entry)

    # Reuse the shared package path and size validation.
    build_package(files)
    validate_install_package(files)

    targets: dict[str, Path] = {}

    for name in sorted(files):
        target = root / name

        if not target.resolve().is_relative_to(root):
            raise ValueError("Unsafe installation path")

        for parent in target.parents:
            if parent == root:
                break

            if parent.is_symlink():
                raise ValueError("Symbolic link in destination")

            if parent.exists() and not parent.is_dir():
                raise ValueError("Destination path conflict")

        if target.exists() or target.is_symlink():
            raise FileExistsError(
                f"Refusing to overwrite: {name}"
            )

        targets[name] = target

    installed: list[Path] = []

    try:
        for name, target in targets.items():
            target.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            with target.open("xb") as output:
                installed.append(target)
                output.write(files[name])

    except Exception:
        for target in reversed(installed):
            target.unlink(missing_ok=True)
        raise

    for target in installed:
        print(f"Installed: {target.relative_to(root)}")

    print(f"Installed {len(installed)} files")

    return installed

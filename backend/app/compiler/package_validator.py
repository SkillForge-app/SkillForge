import json
import re
import tomllib
from collections.abc import Mapping
from typing import Any
from pathlib import PurePosixPath, PureWindowsPath

import yaml

from backend.app.compiler.native_skill import (
    SKILL_DIRECTORIES,
    SKILL_NAME_PATTERN,
)
from backend.app.compiler.reference_files import expected_reference_files
from backend.app.compiler.schema_loader import load_platform_schema


class PackageValidationError(ValueError):
    """Raised when a generated package is invalid."""


def validate_file_paths(
    files: Mapping[str, str],
) -> None:
    seen: set[str] = set()

    for filename, content in files.items():
        if not isinstance(filename, str):
            raise PackageValidationError(
                "Invalid filename."
            )

        if not isinstance(content, str):
            raise PackageValidationError(
                f"Invalid content: {filename}"
            )

        path = PurePosixPath(filename)
        windows_path = PureWindowsPath(filename)

        if (
            not filename
            or path.is_absolute()
            or windows_path.drive
            or "\\" in filename
            or ".." in path.parts
            or path.as_posix() != filename
            or filename == "."
        ):
            raise PackageValidationError(
                f"Unsafe path: {filename}"
            )

        for part in path.parts:
            if (
                re.search(r'[<>:"|?*\x00-\x1f]', part)
                or part.endswith((" ", "."))
                or PureWindowsPath(part).is_reserved()
            ):
                raise PackageValidationError(
                    f"Invalid path component: {filename}"
                )

        normalized = filename.casefold()

        if normalized in seen:
            raise PackageValidationError(
                f"Duplicate path: {filename}"
            )

        seen.add(normalized)

        if not content.strip():
            raise PackageValidationError(
                f"Empty file: {filename}"
            )

    for filename in seen:
        for parent in PurePosixPath(filename).parents:
            if parent.as_posix() in seen:
                raise PackageValidationError(
                    f"Conflicting file path: {filename}"
                )


def validate_skill_file(
    filename: str,
    content: str,
) -> None:
    lines = content.splitlines()

    if not lines or lines[0] != "---":
        raise PackageValidationError(
            "Missing skill frontmatter."
        )

    try:
        end = lines.index("---", 1)

        metadata = yaml.safe_load(
            "\n".join(lines[1:end])
        )

    except (ValueError, yaml.YAMLError) as exc:
        raise PackageValidationError(
            "Invalid skill frontmatter."
        ) from exc

    if not isinstance(metadata, dict):
        raise PackageValidationError(
            "Invalid skill metadata."
        )

    name = metadata.get("name")
    description = metadata.get("description")

    if (
        not isinstance(name, str)
        or len(name) > 64
        or SKILL_NAME_PATTERN.fullmatch(name) is None
    ):
        raise PackageValidationError(
            "Invalid skill name."
        )

    if name != PurePosixPath(filename).parent.name:
        raise PackageValidationError(
            "Skill name does not match directory."
        )

    if (
        not isinstance(description, str)
        or not description.strip()
        or len(description) > 1024
    ):
        raise PackageValidationError(
            "Invalid skill description."
        )

    if not "\n".join(lines[end + 1:]).strip():
        raise PackageValidationError(
            "Empty skill instructions."
        )


def validate_reference_files(
    files: Mapping[str, str],
    spec: Mapping[str, Any],
    platform: str,
) -> None:
    """Every reference file the spec lists is in the package, and not empty."""
    for path in expected_reference_files(spec, platform):
        content = files.get(path)
        if not isinstance(content, str) or not content.strip():
            raise PackageValidationError(
                f"Missing reference file: {path}"
            )


def validate_package(
    files: Mapping[str, str],
    platform: str,
    *,
    spec: Mapping[str, Any] | None = None,
) -> None:
    """With `spec`, also checks that every reference file it lists is in the package."""
    if platform not in SKILL_DIRECTORIES and platform not in {"chatgpt", "generic"}:
        raise PackageValidationError(
            f"Unsupported platform: {platform}"
        )

    if not files:
        raise PackageValidationError(
            "Package is empty."
        )

    validate_file_paths(files)

    if spec is not None:
        validate_reference_files(files, spec, platform)

    schema = load_platform_schema(platform)

    for required_file in (
        schema.instruction_file,
        schema.config_file,
    ):
        if required_file not in files:
            raise PackageValidationError(
                f"Missing required file: {required_file}"
            )

    try:
        if platform == "claude_code":
            config = json.loads(
                files[schema.config_file]
            )

            if not isinstance(config, dict):
                raise PackageValidationError(
                    "Invalid Claude configuration."
                )

            permissions = config.get("permissions")

            if not isinstance(permissions, dict):
                raise PackageValidationError(
                    "Missing Claude permissions."
                )

            for key in ("allow", "ask", "deny"):
                rules = permissions.get(key)

                if (
                    not isinstance(rules, list)
                    or not all(
                        isinstance(rule, str)
                        for rule in rules
                    )
                ):
                    raise PackageValidationError(
                        f"Invalid permission rules: {key}"
                    )

        elif platform == "codex":
            config = tomllib.loads(
                files[schema.config_file]
            )

            approval_policy = config.get("approval_policy")
            if not isinstance(approval_policy, str) or approval_policy not in ('on-request', 'never'):
                raise PackageValidationError(
                    "Invalid Codex approval policy."
                )

            sandbox_mode = config.get("sandbox_mode")
            if not isinstance(sandbox_mode, str) or sandbox_mode not in ('read-only', 'workspace-write'):
                raise PackageValidationError(
                    "Invalid Codex sandbox mode."
                )

            web_search = config.get("web_search")
            if not isinstance(web_search, str) or web_search not in ('disabled', 'cached', 'live'):
                raise PackageValidationError(
                    "Invalid Codex web search mode."
                )

    except (
        json.JSONDecodeError,
        tomllib.TOMLDecodeError,
    ) as exc:
        raise PackageValidationError(
            "Invalid platform configuration."
        ) from exc

    if platform in {"chatgpt", "generic"}:
        try:
            manifest = json.loads(files[schema.config_file])
        except json.JSONDecodeError as exc:
            raise PackageValidationError(
                "Invalid package manifest."
            ) from exc

        if not isinstance(manifest, dict):
            raise PackageValidationError("Invalid package manifest.")

        if manifest.get("platform") != platform:
            raise PackageValidationError("Invalid manifest platform.")

        if manifest.get("instruction_file") != schema.instruction_file:
            raise PackageValidationError("Invalid instruction file.")

        name = manifest.get("name")
        if (
            not isinstance(name, str)
            or len(name) > 64
            or SKILL_NAME_PATTERN.fullmatch(name) is None
        ):
            raise PackageValidationError("Invalid skill name.")

        version = manifest.get("version")
        if not isinstance(version, str) or not version.strip():
            raise PackageValidationError("Invalid skill version.")

        if manifest.get("autonomy_level") not in ("low", "medium", "high"):
            raise PackageValidationError("Invalid autonomy level.")

        if not files[schema.instruction_file].startswith("# "):
            raise PackageValidationError("Invalid Markdown instructions.")

        return

    directory = SKILL_DIRECTORIES[platform]

    skill_files = [
        filename
        for filename in files
        if filename.startswith(f"{directory}/")
        and filename.endswith("/SKILL.md")
    ]

    if len(skill_files) != 1:
        raise PackageValidationError(
            "Package must contain exactly one SKILL.md."
        )

    filename = skill_files[0]

    relative_path = PurePosixPath(filename).relative_to(
        directory
    )

    if len(relative_path.parts) != 2:
        raise PackageValidationError(
            "Invalid skill directory structure."
        )

    validate_skill_file(filename, files[filename])
import hashlib
from uuid import UUID

from backend.app.schemas.package_preview import (
    InstallationResponse,
    PackagePreviewFile,
    PackagePreviewResponse,
)


def build_preview(
    compilation_id: UUID,
    platform: str,
    checksum: str,
    files: dict[str, bytes],
) -> PackagePreviewResponse:
    entries: list[PackagePreviewFile] = []

    for path, data in sorted(files.items()):
        content: str | None
        encoding: str | None

        try:
            content = data.decode("utf-8")
            encoding = "utf-8"
        except UnicodeDecodeError:
            content = None
            encoding = None

        entries.append(
            PackagePreviewFile(
                path=path,
                size_bytes=len(data),
                checksum=hashlib.sha256(data).hexdigest(),
                content=content,
                encoding=encoding,
            )
        )

    return PackagePreviewResponse(
        compilation_id=compilation_id,
        target_platform=platform,
        checksum=checksum,
        file_count=len(entries),
        files=entries,
    )


def build_installation(
    compilation_id: UUID,
    platform: str,
    files: dict[str, bytes],
) -> InstallationResponse:
    prefixes = {
        "claude_code": ".claude/skills/",
        "codex": ".agents/skills/",
    }

    destination: str | None = None

    if platform in prefixes:
        prefix = prefixes[platform]
        candidates = [
            path
            for path in files
            if path.startswith(prefix)
            and path.endswith("/SKILL.md")
            and len(path.split("/")) == 4
        ]

        if len(candidates) != 1:
            raise ValueError("Native skill entry file unavailable")

        destination = candidates[0].rsplit("/", 1)[0]

        steps = [
            "Download the ZIP package.",
            "Review the package contents before installation.",
            "Extract into your project root without overwriting existing files.",
            f"Verify that {candidates[0]} exists.",
            "Open the project in the target coding agent.",
        ]

    elif platform == "chatgpt":
        if "INSTRUCTIONS.md" not in files:
            raise ValueError("Instructions file unavailable")

        steps = [
            "Download and extract the ZIP package.",
            "Open INSTRUCTIONS.md and review its contents.",
            "Copy the instructions into your chosen ChatGPT configuration.",
            "Test the instructions before regular use.",
        ]

    elif platform == "generic":
        if "SKILL.md" not in files:
            raise ValueError("Skill file unavailable")

        steps = [
            "Download and extract the ZIP package.",
            "Open and review SKILL.md.",
            "Use the Markdown instructions in your compatible assistant.",
        ]

    else:
        raise ValueError("Unsupported target platform")

    return InstallationResponse(
        compilation_id=compilation_id,
        target_platform=platform,
        destination_path=destination,
        steps=steps,
    )

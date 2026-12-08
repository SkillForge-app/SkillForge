"""Compile a local SkillSpec using the shared backend compilers."""

from pathlib import Path

from backend.app.compiler.compilers.claude_compiler import ClaudeCompiler
from backend.app.compiler.compilers.codex_compiler import CodexCompiler
from backend.app.services.package_builder import build_package
from backend.app.spec.validator import load_spec


def compile_skill(
    source: Path,
    platform: str,
    output: Path,
) -> Path:
    spec = load_spec(source)

    compilers = {
        "claude": ClaudeCompiler,
        "codex": CodexCompiler,
    }

    compiler_class = compilers.get(platform)

    if compiler_class is None:
        raise ValueError("Unsupported platform")

    generated = compiler_class().compile(
        spec.model_dump(mode="json")
    )

    package = build_package({
        name: content.encode("utf-8")
        for name, content in generated.items()
    })

    output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with output.open("xb") as file:
        file.write(package.data)

    print(f"Package: {output}")
    print(f"SHA-256: {package.checksum}")
    print(f"Files: {package.file_count}")
    print(f"Size: {package.size_bytes} bytes")

    return output

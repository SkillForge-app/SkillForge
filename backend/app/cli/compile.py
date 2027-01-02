"""Compile a local SkillSpec using the shared backend compilers."""

from pathlib import Path

from collections.abc import Callable
from backend.app.compiler.base_compiler import BaseCompiler
from backend.app.compiler.compilers.claude_compiler import ClaudeCompiler
from backend.app.compiler.compilers.codex_compiler import CodexCompiler
from backend.app.compiler.compilers.chatgpt_compiler import ChatGPTCompiler
from backend.app.compiler.compilers.generic_compiler import GenericMarkdownCompiler
from backend.app.compiler.reference_files import reference_paths
from backend.app.pipeline.spec_safety_adapter import ensure_manual_spec_safe
from backend.app.services.package_builder import build_package
from backend.app.spec.validator import load_spec


def compile_skill(
    source: Path,
    platform: str,
    output: Path,
) -> Path:
    spec = load_spec(source)

    compilers: dict[str, Callable[[], BaseCompiler]] = {
        "claude": ClaudeCompiler,
        "codex": CodexCompiler,
        "chatgpt": ChatGPTCompiler,
        "generic": GenericMarkdownCompiler,
    }

    compiler_class = compilers.get(platform)

    if compiler_class is None:
        raise ValueError("Unsupported platform")

    if output.exists() or output.is_symlink():
        raise FileExistsError("Refusing to overwrite existing package")

    spec_data = spec.model_dump(mode="json")

    ensure_manual_spec_safe(spec_data)

    # Reference files are read next to the spec, at the path the spec gives each
    # (references/<id>.md); the compiler refuses a package that lacks one.
    reference_files = {
        path: (source.parent / path).read_text(encoding="utf-8")
        for path in reference_paths(spec_data)
        if (source.parent / path).is_file()
    }

    generated = compiler_class().compile(spec_data, reference_files=reference_files)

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

import json

import pytest

from backend.app.compiler.compilers.chatgpt_compiler import ChatGPTCompiler
from backend.app.compiler.compilers.generic_compiler import GenericMarkdownCompiler
from backend.app.compiler.package_validator import (
    PackageValidationError,
    validate_package,
)
from backend.app.cli.install import validate_install_package
from backend.app.cli.main import build_parser
from backend.app.services.compilation_service import COMPILERS
from backend.app.services.package_builder import build_package
from backend.tests.skillspec_fixtures import load_valid_spec


PLATFORMS = [
    ("chatgpt", ChatGPTCompiler, "INSTRUCTIONS.md"),
    ("generic", GenericMarkdownCompiler, "SKILL.md"),
]


@pytest.mark.parametrize("platform,compiler,filename", PLATFORMS)
def test_compile_and_validate(platform, compiler, filename):
    spec = load_valid_spec()
    files = compiler().compile(spec)

    assert set(files) == {filename, "manifest.json"}
    assert files[filename].startswith("# ")
    assert "## Guardrails" in files[filename]
    assert "## Tools" in files[filename]

    manifest = json.loads(files["manifest.json"])
    assert manifest["platform"] == platform
    assert manifest["instruction_file"] == filename

    validate_package(files, platform)
    assert files == compiler().compile(spec)


@pytest.mark.parametrize("platform,compiler,filename", PLATFORMS)
def test_package_build_and_install(platform, compiler, filename):
    files = compiler().compile(load_valid_spec())
    encoded = {name: value.encode("utf-8") for name, value in files.items()}

    package = build_package(encoded)
    assert package.file_count == 2
    assert package.size_bytes > 0

    validate_install_package(encoded)


@pytest.mark.parametrize("platform,compiler,filename", PLATFORMS)
def test_missing_instruction(platform, compiler, filename):
    files = compiler().compile(load_valid_spec())
    del files[filename]

    with pytest.raises(PackageValidationError):
        validate_package(files, platform)


@pytest.mark.parametrize("platform,compiler,filename", PLATFORMS)
def test_invalid_manifest(platform, compiler, filename):
    files = compiler().compile(load_valid_spec())
    files["manifest.json"] = "{}"

    with pytest.raises(PackageValidationError):
        validate_package(files, platform)


@pytest.mark.parametrize("platform,compiler,filename", PLATFORMS)
def test_invalid_spec(platform, compiler, filename):
    with pytest.raises(ValueError):
        compiler().compile({})


@pytest.mark.parametrize("platform,compiler,filename", PLATFORMS)
def test_registry(platform, compiler, filename):
    assert COMPILERS[platform] is compiler


@pytest.mark.parametrize("platform,compiler,filename", PLATFORMS)
def test_cli_platform(platform, compiler, filename):
    args = build_parser().parse_args([
        "compile", "skill.yaml",
        "--platform", platform,
        "--output", "package.zip",
    ])
    assert args.platform == platform


@pytest.mark.parametrize("platform,compiler,filename", PLATFORMS)
def test_install_rejects_unexpected_file(platform, compiler, filename):
    files = compiler().compile(load_valid_spec())
    files["unexpected.py"] = "print(1)"

    encoded = {name: value.encode("utf-8") for name, value in files.items()}

    with pytest.raises(ValueError):
        validate_install_package(encoded)

import pytest
import yaml

from backend.app.compiler.compilers.claude_compiler import ClaudeCompiler
from backend.app.compiler.compilers.codex_compiler import CodexCompiler
from backend.app.compiler.spec_adapter import get_validated_spec
from backend.app.cli.install import validate_install_package
from backend.tests.skillspec_fixtures import load_valid_spec


@pytest.mark.parametrize(
    "compiler,target,directory",
    [
        (ClaudeCompiler, "claude", ".claude/skills"),
        (CodexCompiler, "codex", ".agents/skills"),
    ],
)
def test_writer_description_and_templates(compiler, target, directory):
    spec = get_validated_spec(load_valid_spec())
    name = spec["skill"]["name"]
    description = "Use for reviewed AI engineering tasks."

    files = compiler().compile(
        spec,
        descriptions={target: description},
    )

    root = f"{directory}/{name}"
    content = files[f"{root}/SKILL.md"]
    metadata = yaml.safe_load(content.split("---", 2)[1])

    assert metadata["description"] == description

    outputs = [
        output for output in spec["outputs"]
        if output.get("template")
    ]

    assert outputs

    for output in outputs:
        template = output["template"]
        assert f"{root}/{template}" in files
        assert template in content

        body = files[f"{root}/{template}"]
        title = output.get("title") or output["id"]

        assert "# " + " ".join(title.split()) in body

        for section in output["sections"]:
            assert "## " + " ".join(section.split()) in body

    validate_install_package({
        path: text.encode("utf-8")
        for path, text in files.items()
    })

    fallback = compiler().compile(spec)
    metadata = yaml.safe_load(
        fallback[f"{root}/SKILL.md"].split("---", 2)[1]
    )

    assert metadata["description"] == spec["skill"]["summary"]


@pytest.mark.parametrize("description", ["", "x" * 1025, "<invalid>"])
def test_invalid_writer_description(description):
    with pytest.raises(ValueError):
        ClaudeCompiler().compile(
            load_valid_spec(),
            descriptions={"claude": description},
        )

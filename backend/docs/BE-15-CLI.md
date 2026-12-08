# BE-15: SkillForge CLI

## Installation

    uv sync --project backend --locked --group dev
    source backend/.venv/bin/activate
    skillforge --help
    skillforge --version

## Create

    skillforge create "Python code review assistant" --platform claude -o skill.json

## Compile

    skillforge compile skill.json --platform claude -o claude.zip
    skillforge compile skill.json --platform codex -o codex.zip

## Install

    mkdir -p example-project
    skillforge install claude.zip --destination example-project

## Security

- No file overwrite.
- Unsafe paths and symbolic links rejected.
- Package size and structure validation.
- Unexpected package files rejected.
- Only install packages from trusted sources.

## Verification

- Claude and Codex compilation passed.
- Local installation passed.
- Fake pipeline end-to-end passed.
- 31 CLI tests passed.

## Pending

- Confirm Project Specification section 12.
- Confirm manual spec safety policy.
- Verify real AI generation and agent activation.

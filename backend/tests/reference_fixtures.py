"""A spec that lists reference files, and the Markdown AI's design step would give for them.

The shared fixture (fixtures/skillspec.yaml) lists none, so the compiler tests that do not care
about references need no files; these helpers are for the tests that do."""

import json
from typing import Any

from backend.tests.skillspec_fixtures import load_valid_spec

REFERENCES = [
    {
        "id": "rag-patterns",
        "file": "references/rag-patterns.md",
        "title": "Retrieval-augmented generation patterns",
        "sources": ["src-rag-paper"],
    },
    {
        "id": "evaluation-checklist",
        "file": "references/evaluation-checklist.md",
        "title": "Success criteria and evaluation checklist",
        "sources": ["src-claude-evals"],
    },
]

REFERENCE_FILES = {
    "references/rag-patterns.md": "# Retrieval-augmented generation patterns\n\nChunk, embed, retrieve.\n",
    "references/evaluation-checklist.md": "# Success criteria and evaluation checklist\n\nAgree on criteria first.\n",
}


def spec_with_references() -> dict[str, Any]:
    spec = json.loads(json.dumps(load_valid_spec(), default=str))
    spec["knowledge"]["references"] = [dict(reference) for reference in REFERENCES]
    spec["procedures"][0]["uses"] = ["rag-patterns", "evaluation-checklist"]
    spec["procedures"][1]["uses"] = ["evaluation-checklist"]
    return spec

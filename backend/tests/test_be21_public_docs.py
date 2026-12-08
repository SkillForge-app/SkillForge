import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "api"


def test_public_contract_matches_source():
    source = ROOT / "contracts" / "openapi.v1.json"
    assert (DOCS / "openapi.json").read_bytes() == source.read_bytes()


def test_public_documentation_page():
    html = (DOCS / "index.html").read_text()
    assert "SkillForge API Documentation" in html
    assert 'spec-url="./openapi.json"' in html


def test_public_contract_is_valid():
    spec = json.loads((DOCS / "openapi.json").read_text())
    assert spec["openapi"].startswith("3.")
    assert "/health" in spec["paths"]
    assert spec["components"]["schemas"]

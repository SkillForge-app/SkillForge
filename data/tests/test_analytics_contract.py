"""DE-12: the five JSON Schemas of the analytics events (data/contracts/analytics/v1/), checked on examples. No database.

The schemas describe the whole event as written to `analytics.events` (envelope and properties). Each wrong example changes ONE thing of a good
one, so a refusal is about that thing only. The proposal is docs/proposals/de-12-analytics-events.md.
"""
import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts" / "analytics" / "v1"
EVENTS = ("skill_request_started", "skill_request_completed", "skill_request_failed", "skill_package_downloaded", "skill_rated")
ID = "0b9f3a52-6c1e-4d77-9a35-1f2e8c4d7a10"


def load(name: str) -> dict:
    return json.loads((CONTRACTS / f"{name}.schema.json").read_text(encoding="utf-8"))


def event(name, producer, source, properties, **envelope):
    return {"event_id": ID, "event_name": name, "schema_version": 1, "occurred_at": "2026-12-13T10:00:00Z",
            "producer": producer, "source": source, "properties": properties, **envelope}


GOOD = {
    "skill_request_started": event("skill_request_started", "backend", "api",
                                   {"request_id": ID, "platforms": ["claude_code", "chatgpt"], "domain": "technology/ai"}),
    "skill_request_completed": event("skill_request_completed", "worker", "worker",
                                     {"request_id": ID, "platforms": ["codex"], "cost_usd": "0.123456", "duration_ms": 900,
                                      "input_tokens": 10, "output_tokens": 5, "model": "openrouter/x-1"}, actor_key="a" * 64),
    "skill_request_failed": event("skill_request_failed", "worker", "worker",
                                  {"request_id": ID, "platforms": ["generic"], "failure_code": "budget_exceeded", "cost_usd": "1.5"}),
    "skill_package_downloaded": event("skill_package_downloaded", "frontend", "api", {"request_id": ID}, platform="codex"),
    "skill_rated": event("skill_rated", "backend", "api", {"request_id": ID, "rating": 5}, platform="generic", actor_key=None),
}


def validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(load(name))


def refused(name: str, example: dict) -> bool:
    return bool(list(validator(name).iter_errors(example)))


@pytest.mark.parametrize("name", EVENTS)
def test_the_schema_is_a_valid_draft_2020_12_schema_that_refuses_extra_fields(name):
    schema = load(name)
    Draft202012Validator.check_schema(schema)
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["additionalProperties"] is False and schema["properties"]["properties"]["additionalProperties"] is False


def test_there_is_one_schema_per_event_and_no_other_file():
    assert sorted(p.name for p in CONTRACTS.iterdir()) == sorted(f"{name}.schema.json" for name in EVENTS)


@pytest.mark.parametrize("name", EVENTS)
def test_a_correct_example_is_accepted(name):
    errors = [e.message for e in validator(name).iter_errors(GOOD[name])]
    assert errors == []


def a(name, change):
    example = copy.deepcopy(GOOD[name])
    change(example)
    return example


WRONG = {
    "extra property (a prompt)": ("skill_request_started", lambda e: e["properties"].update(prompt="make me a skill")),
    "extra field in the envelope": ("skill_rated", lambda e: e.update(ip="203.0.113.7")),
    "platform not in the list": ("skill_request_started", lambda e: e["properties"].update(platforms=["gemini"])),
    "empty platforms": ("skill_request_completed", lambda e: e["properties"].update(platforms=[])),
    "platforms repeated": ("skill_request_failed", lambda e: e["properties"].update(platforms=["codex", "codex"])),
    "platforms missing": ("skill_request_started", lambda e: e["properties"].pop("platforms")),
    "platforms is a string": ("skill_request_completed", lambda e: e["properties"].update(platforms="codex")),
    "platform column on a request event": ("skill_request_started", lambda e: e.update(platform="codex")),
    "download without a platform": ("skill_package_downloaded", lambda e: e.pop("platform")),
    "download with a platform not in the list": ("skill_package_downloaded", lambda e: e.update(platform="gemini")),
    "rating 0": ("skill_rated", lambda e: e["properties"].update(rating=0)),
    "rating 6": ("skill_rated", lambda e: e["properties"].update(rating=6)),
    "rating not whole": ("skill_rated", lambda e: e["properties"].update(rating=3.5)),
    "rating missing": ("skill_rated", lambda e: e["properties"].pop("rating")),
    "negative cost": ("skill_request_completed", lambda e: e["properties"].update(cost_usd="-0.1")),
    "cost with 7 decimals": ("skill_request_completed", lambda e: e["properties"].update(cost_usd="0.1234567")),
    "cost as a JSON number": ("skill_request_completed", lambda e: e["properties"].update(cost_usd=0.5)),
    "failure code missing": ("skill_request_failed", lambda e: e["properties"].pop("failure_code")),
    "failure code is a sentence": ("skill_request_failed", lambda e: e["properties"].update(failure_code="the model said no")),
    "schema version 2": ("skill_rated", lambda e: e.update(schema_version=2)),
    "wrong source": ("skill_request_completed", lambda e: e.update(source="api")),
    "request id not a uuid": ("skill_rated", lambda e: e["properties"].update(request_id="abc")),
    "negative duration": ("skill_request_completed", lambda e: e["properties"].update(duration_ms=-1)),
    "actor key in clear": ("skill_rated", lambda e: e.update(actor_key="jane@example.org")),
    "event name of another event": ("skill_rated", lambda e: e.update(event_name="skill_request_started")),
    "domain empty": ("skill_request_started", lambda e: e["properties"].update(domain="")),
    "domain only spaces": ("skill_request_started", lambda e: e["properties"].update(domain="   ")),
}


@pytest.mark.parametrize("case", WRONG)
def test_a_wrong_example_is_refused(case):
    name, change = WRONG[case]
    assert refused(name, a(name, change)), f"accepted: {case}"


def test_the_wrong_examples_cover_every_event():
    assert {name for name, _ in WRONG.values()} == set(EVENTS)


@pytest.mark.parametrize("domain", ["technology/ai", "ai", "a b", " x "])
def test_the_domain_rule_is_the_one_of_knowledge_is_valid_domains_not_a_format(domain):
    """knowledge.is_valid_domains() only asks for a value that is not empty after btrim; it has no format such as area/sub."""
    assert not refused("skill_request_started", a("skill_request_started", lambda e: e["properties"].update(domain=domain)))

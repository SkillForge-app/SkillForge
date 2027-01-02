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
SKILL = "5d1c2a9e-7b34-4f0a-8e61-2c9d4b7a1f30"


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
    "skill_package_downloaded": event("skill_package_downloaded", "frontend", "api", {"request_id": ID, "skill_id": SKILL, "skill_version": 3}, platform="codex"),
    "skill_rated": event("skill_rated", "backend", "api", {"request_id": ID, "skill_id": SKILL, "skill_version": 3, "rating": 5}, platform="generic", actor_key=None),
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
    "failure code 'blocked.' (a dot and nothing after it)": ("skill_request_failed", lambda e: e["properties"].update(failure_code="blocked.")),
    "failure code 'blocked..x' (two dots in a row)": ("skill_request_failed", lambda e: e["properties"].update(failure_code="blocked..x")),
    "failure code 'Blocked.x' (a capital)": ("skill_request_failed", lambda e: e["properties"].update(failure_code="Blocked.x")),
    "failure code with two dots": ("skill_request_failed", lambda e: e["properties"].update(failure_code="blocked.a.b")),
    "failure code starting with a dot": ("skill_request_failed", lambda e: e["properties"].update(failure_code=".blocked")),
    "failure code with a category that is too long": ("skill_request_failed", lambda e: e["properties"].update(failure_code="blocked." + "a" * 65)),
    "cost with a failure code other than budget_exceeded": ("skill_request_failed", lambda e: e["properties"].update(failure_code="worker_timeout")),
    "cost with a blocked.<category> failure code": ("skill_request_failed", lambda e: e["properties"].update(failure_code="blocked.policy")),
    "failed event from a third producer": ("skill_request_failed", lambda e: e.update(producer="frontend", source="api")),
    "failed event from the data producer": ("skill_request_failed", lambda e: e.update(producer="data", source="worker")),
    "failed event from backend with source worker": ("skill_request_failed", lambda e: e.update(producer="backend", source="worker")),
    "failed event from worker with source api": ("skill_request_failed", lambda e: e.update(producer="worker", source="api")),
    "download without skill_id": ("skill_package_downloaded", lambda e: e["properties"].pop("skill_id")),
    "rating without skill_id": ("skill_rated", lambda e: e["properties"].pop("skill_id")),
    "download without skill_version": ("skill_package_downloaded", lambda e: e["properties"].pop("skill_version")),
    "skill_version 0": ("skill_rated", lambda e: e["properties"].update(skill_version=0)),
    "skill_version not whole": ("skill_package_downloaded", lambda e: e["properties"].update(skill_version=1.5)),
    "skill_id not a uuid": ("skill_rated", lambda e: e["properties"].update(skill_id="abc")),
    "request_id given but not a uuid (it is optional, not free)": ("skill_package_downloaded", lambda e: e["properties"].update(request_id="abc")),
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


KNOWN_CODES = [
    # worker (Backend, 17 December); open_questions, invalid_spec, provider_unavailable, budget_exceeded and deadline_exceeded are also AI's
    "queue_unavailable", "worker_failure", "pipeline_initialization_failed", "internal_error", "gap_check_unavailable", "clarification_loop",
    "missing_safety_clearance", "safety_clearance_mismatch", "missing_analysis", "open_questions", "empty_result", "invalid_spec",
    "description_refused", "provider_unavailable", "budget_exceeded", "deadline_exceeded", "job_timeout",
    # compiler (proposed by Backend)
    "compile_timeout", "compile_dependency_unavailable", "package_storage_unavailable", "package_creation_or_storage_failed",
    "compile_failure", "executor_failure",
    # AI only
    "invalid_request", "not_screened", "retry_later", "blocked.prompt_injection",
]


@pytest.mark.parametrize("code", [*KNOWN_CODES, "a_code_nobody_has_sent_yet"])
def test_every_known_failure_code_and_any_other_code_of_the_pattern_is_accepted(code):
    """The list is open (the worker's and the compile's codes are Backend's): the pattern is what is checked, not a list."""
    assert not refused("skill_request_failed", failed("worker", "worker", failure_code=code)), code


def test_the_known_codes_are_listed_once_and_all_of_them_are_in_the_proposal():
    assert len(KNOWN_CODES) == len(set(KNOWN_CODES))
    text = (CONTRACTS.parents[2] / "docs" / "proposals" / "de-12-analytics-events.md").read_text(encoding="utf-8")
    missing = [code for code in KNOWN_CODES if f"`{code}`" not in text]
    assert missing == [], f"codes of the test that the proposal does not name: {missing}"


def failed(producer, source, **properties):
    base = {"request_id": ID, "platforms": ["codex"], "failure_code": "budget_exceeded"}
    return event("skill_request_failed", producer, source, {**base, **properties})


@pytest.mark.parametrize("producer, source", [("worker", "worker"), ("backend", "api")])
def test_a_failed_event_with_cost_and_budget_exceeded_is_accepted_from_the_worker_and_from_backend_before_the_worker(producer, source):
    assert not refused("skill_request_failed", failed(producer, source, cost_usd="0.500000"))


@pytest.mark.parametrize("code", ["invalid_request", "worker_timeout", "blocked.policy", "budget_exceeded_x"])
def test_cost_usd_is_allowed_on_a_failed_event_only_for_budget_exceeded(code):
    assert refused("skill_request_failed", failed("worker", "worker", failure_code=code, cost_usd="0.1"))
    assert not refused("skill_request_failed", failed("worker", "worker", failure_code=code))


@pytest.mark.parametrize("producer, source", [("backend", "api"), ("worker", "worker")])
def test_a_failure_before_the_worker_without_cost_is_accepted_for_any_code(producer, source):
    assert not refused("skill_request_failed", failed(producer, source, failure_code="invalid_request"))


@pytest.mark.parametrize("producer, source", [("frontend", "api"), ("data", "worker"), ("data", "api"), ("backend", "worker"), ("worker", "api")])
def test_a_third_producer_or_a_wrong_pair_is_refused_on_a_failed_event(producer, source):
    assert refused("skill_request_failed", failed(producer, source))


def test_the_other_request_events_keep_their_own_producer():
    assert refused("skill_request_completed", a("skill_request_completed", lambda e: e.update(producer="backend", source="api")))
    assert refused("skill_request_started", a("skill_request_started", lambda e: e.update(producer="worker", source="worker")))


def test_a_rating_without_a_platform_is_accepted_but_a_download_without_one_is_not():
    assert not refused("skill_rated", a("skill_rated", lambda e: e.pop("platform")))
    assert refused("skill_package_downloaded", a("skill_package_downloaded", lambda e: e.pop("platform")))


@pytest.mark.parametrize("name", ["skill_package_downloaded", "skill_rated"])
def test_request_id_is_optional_on_a_download_and_on_a_rating(name):
    assert not refused(name, a(name, lambda e: e["properties"].pop("request_id")))


@pytest.mark.parametrize("name", ["skill_package_downloaded", "skill_rated"])
def test_skill_id_and_skill_version_are_required_on_a_download_and_on_a_rating(name):
    for field in ("skill_id", "skill_version"):
        assert refused(name, a(name, lambda e, field=field: e["properties"].pop(field)))

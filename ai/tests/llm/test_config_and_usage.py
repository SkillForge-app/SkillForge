import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.llm import (
    ConfigError,
    FakeGateway,
    LLMUnavailable,
    complete,
    complete_sync,
    load_config,
    record_calls,
    track_usage,
)
from core.llm.usage import CallRecord, log_call
from tests.llm.helpers import Greeting

INPUTS = {"name": "Ziad", "platform": "Claude"}
AI_ROOT = Path(__file__).resolve().parents[2]


def test_importing_core_keeps_litellm_on_its_bundled_price_map() -> None:
    """LiteLLM downloads its price map from GitHub when it is imported, unless this variable is
    set. Any `import core...` sets it, before anything in core (or BE) imports litellm."""
    env = {k: v for k, v in os.environ.items() if k != "LITELLM_LOCAL_MODEL_COST_MAP"}
    code = "import os, core; print(os.environ.get('LITELLM_LOCAL_MODEL_COST_MAP'))"
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=AI_ROOT, env=env, capture_output=True, text=True
    )
    assert out.stdout.strip() == "True", out.stderr


PRICES = (
    "input_cost_per_token",
    "output_cost_per_token",
    "cache_read_input_token_cost",
    "cache_creation_input_token_cost",
)


def test_openrouter_prices_match_the_direct_anthropic_prices() -> None:
    """models.yaml: OpenRouter charges Anthropic's own per-token prices, so each OpenRouter
    entry must price a call like the direct entry for the same model (used when OpenRouter
    reports no cost)."""
    info = load_config().model_info
    prefix = "openrouter/anthropic/"
    pairs = [
        (name, name.removeprefix(prefix).replace(".", "-"))
        for name in info
        if name.startswith(prefix) and name.removeprefix(prefix).replace(".", "-") in info
    ]
    assert pairs  # at least Sonnet and Haiku have both entries
    for openrouter, direct in pairs:
        for price in PRICES:
            assert info[openrouter].get(price) == info[direct].get(price), (openrouter, price)


def test_default_config_has_the_contract_roles() -> None:
    config = load_config()
    assert {"default", "analysis", "extraction", "judge", "embedding"} <= config.roles.keys()
    assert config.role("embedding").dimensions == 384
    assert config.role("analysis").model == "openrouter/anthropic/claude-sonnet-5.5"
    assert config.role("extraction").model == "openrouter/anthropic/claude-haiku-5.5"


def test_claude_roles_follow_claude_5_5_rules() -> None:
    config = load_config()
    for name, role in config.roles.items():
        if "claude-" in role.model and ("5-5" in role.model or "5.5" in role.model):
            assert role.temperature is None, f"{name}: Claude 5.5 rejects temperature"
            assert (role.max_tokens or 0) >= 16000, f"{name}: thinking needs room"
            assert config.info_for(role.model) is not None, f"{name}: no model_info (no cost)"


def test_every_role_has_a_known_key_and_a_price() -> None:
    from core.llm.config import LOCAL_PREFIX, key_env_for

    config = load_config()
    for name, role in config.roles.items():
        if role.model.startswith(LOCAL_PREFIX):  # runs in-process: no key, no price
            assert role.local is not None and role.dimensions, name
            continue
        assert key_env_for(role.model), f"{name}: unknown provider for {role.model}"
        if role.dimensions is None:  # chat roles must be priced by us
            assert config.info_for(role.model) is not None, f"{name}: no price"


def test_model_info_has_prices() -> None:
    for model, info in load_config().model_info.items():
        assert info["input_cost_per_token"] > 0 and info["output_cost_per_token"] > 0, model
        assert info["litellm_provider"] and info["mode"] == "chat", model


def test_env_overrides_one_role(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SKILLFORGE_MODEL_ANALYSIS", "openai/some-model")
    load_config.cache_clear()
    config = load_config()
    assert config.role("analysis").model == "openai/some-model"
    assert config.role("analysis").max_tokens == 16000
    assert config.role("extraction").model.startswith("openrouter/anthropic/")
    assert config.model_info  # overrides keep the model_info block


def test_unknown_role() -> None:
    with pytest.raises(ConfigError, match="known roles: .*analysis"):
        load_config().role("nope")


def test_bad_config_file(tmp_path: Path) -> None:
    path = tmp_path / "models.yaml"
    path.write_text("roles:\n  default:\n    temperature: 0.1\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="cannot load"):
        load_config(path)


def test_track_usage_adds_up_nested_blocks(fake: FakeGateway) -> None:
    fake.register("demo/greet", {"greeting": "Hi", "tone": "warm"})
    with track_usage() as run:
        complete_sync("demo/greet", INPUTS, Greeting)
        with track_usage() as skill:
            log_call(
                CallRecord(
                    call_id="x",
                    kind="complete",
                    model_role="analysis",
                    model="m",
                    input_tokens=100,
                    output_tokens=20,
                    cost_usd=0.5,
                    latency_ms=1,
                    status="ok",
                )
            )
            fake.register_error("demo/greet", LLMUnavailable("down"), times=1)
            with pytest.raises(LLMUnavailable):
                complete_sync("demo/greet", INPUTS, Greeting)
    assert (skill.calls, skill.errors, skill.input_tokens, skill.cost_usd) == (2, 1, 100, 0.5)
    assert (run.calls, run.errors, run.output_tokens, run.cost_usd) == (3, 1, 20, 0.5)


async def test_record_calls_keeps_each_tasks_calls_apart(fake: FakeGateway) -> None:
    """Two concurrent calls, each in its own block: each block sees only its own call; an
    enclosing block (whose context both tasks copied) sees both."""
    fake.register("demo/greet", {"greeting": "Hi", "tone": "warm"})

    async def one() -> list[CallRecord]:
        with record_calls() as records:
            await complete("demo/greet", INPUTS, Greeting)
        return records

    with record_calls() as outer:
        first, second = await asyncio.gather(one(), one())
    assert [len(first), len(second), len(outer)] == [1, 1, 2]
    assert first[0].call_id != second[0].call_id
    assert {r.call_id for r in outer} == {first[0].call_id, second[0].call_id}
    assert first[0].status == "ok" and first[0].fallback == 0

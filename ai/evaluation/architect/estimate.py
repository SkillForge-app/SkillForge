"""What an architect evaluation run will cost, before it runs (AI-07 pre-flight). No model call.

The input side is measured: every request's architect/generate prompt is rendered as it will be
sent, the SkillSpec response schema is added (LiteLLM sends it with every call), and characters
become tokens with a ratio measured on a live run of a prompt of this family (CALIBRATION).

The output side cannot be measured offline. Until a pilot has run, it is the size of the
example specs plus an assumed amount of thinking (OUTPUT_ASSUMPTION). After a pilot, pass its
run folder (`tokens_from`): the mean input and output tokens per architect call and the calls
per request then come from its call log (calls.jsonl), which is the measured basis for the gate.

Three numbers per run:
- expected: the calls per request (assumed, or measured) at the primary model's price;
- high: every request needs all MAX_ATTEMPTS architect calls (repairs carry the previous spec),
  with the high output assumption, at the primary model's price;
- worst: every attempt writes a reply just under max_tokens that fails the schema and needs
  the gateway's repair call (2 calls, the second carrying the first reply), and every call
  goes to the most expensive model of the chain (the fallback). Only the budget cap bounds a
  run near this.

With web knowledge (AI-12) each request is rendered as it will be sent: `research` runs first
with the configured retriever (no model call; the fake one reads the fixture passages), and a
request with passages gets the cited prompts, their passages and the cited response schema.
With `writers` (AI-13/AI-14) the writers' calls are added for every request with passages:
references per spec (assumed until a pilot measures them) x (a write, sometimes a repair) on
writers/references, and one triggers call. A pilot's call log measures each prompt family
(architect/*, writers/references, writers/triggers) separately, by CallRecord.prompt_id.
"""

import asyncio
import json
import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from core.agents.architect import (
    GENERATE,
    MAX_ATTEMPTS,
    RESPONSE_MODEL,
    ArchitectError,
    Research,
    _generate_inputs,
    _repair_inputs,
    prompts_for,
    research,
    response_model_for,
)
from core.agents.writers.references import PROMPT as REFERENCES_PROMPT
from core.agents.writers.references import ReferenceDraft
from core.agents.writers.references import _inputs as reference_inputs
from core.agents.writers.triggers import PROMPT as TRIGGERS_PROMPT
from core.agents.writers.triggers import DescriptionDraft
from core.agents.writers.triggers import _inputs as trigger_inputs
from core.llm import load_config, load_prompt
from core.pipeline import example_spec
from core.spec import load_spec
from evaluation.architect.data import ArchitectItem
from evaluation.common import AI_ROOT

# Measured: E12:analyzer-dev-2026-11-24 (analysis/request v3, the 50 dev requests, live):
# 160,090 input tokens over 47 answered calls (57 calls, 10 provider errors with no tokens).
# Rendered, those prompts average 5,411 characters, plus 2,869 for the RequestAnalysis response
# schema. The answered calls include a few gateway repairs (longer), so the ratio is on the low
# side: it over-counts tokens, which keeps the estimate conservative.
# tests/agents/test_architect_estimate.py re-renders the 5,411 while the prompt is still v3.
CALIBRATION_SOURCE = "E12:analyzer-dev-2026-11-24"
CALIBRATION: dict[str, int] = {
    "input_tokens": 160_090,
    "answered_calls": 47,
    "prompt_chars": 5_411,
    "schema_chars": 2_869,
}
CHARS_PER_TOKEN = (CALIBRATION["prompt_chars"] + CALIBRATION["schema_chars"]) / (
    CALIBRATION["input_tokens"] / CALIBRATION["answered_calls"]
)
# Assumed until a pilot measures it: thinking tokens on top of the spec itself, and how many
# architect calls an average request needs (AI-05 retried 11.5% of its calls for invalid
# output; a whole spec is a longer output, so more).
OUTPUT_ASSUMPTION = {"thinking_expected": 2_000, "thinking_high": 6_000}
CALLS_PER_REQUEST_ASSUMED = 1.3
EXAMPLE_SPECS = AI_ROOT / "examples" / "skillspec"
# The writers (AI-13/AI-14), assumed until a pilot measures them: references per spec (the cited
# prompt asks for 1 to 4), calls per writer job (a write, sometimes a repair), and output tokens
# per call with thinking (expected, high).
REFERENCES_ASSUMED = 3
REFERENCES_HIGH = 4
WRITER_CALLS_ASSUMED = 1.3
WRITER_OUTPUT_ASSUMPTION = {"references": (1_500, 4_000), "triggers": (600, 2_000)}


@dataclass(frozen=True)
class Estimate:
    requests: int
    basis: str  # "assumed output" or "measured: <run folder>"
    input_tokens_per_call: float
    output_tokens_per_call: float  # expected
    output_tokens_high: float
    calls_per_request: float
    expected_usd: float
    high_usd: float
    worst_usd: float
    with_passages: int = 0  # requests that get the cited prompts (AI-12)
    writers: str | None = None  # the writers' part, when they run (AI-13/AI-14)

    def lines(self) -> list[str]:
        per = 1 / self.requests if self.requests else 0.0
        knowledge = (
            [f"{self.with_passages} of {self.requests} requests have passages (cited prompts)"]
            if self.with_passages
            else []
        )
        writers = [f"writers: {self.writers}"] if self.writers else []
        return (
            knowledge
            + writers
            + [
                f"{self.requests} requests; basis: {self.basis}",
                f"per architect call: {self.input_tokens_per_call:,.0f} input tokens, "
                f"{self.output_tokens_per_call:,.0f} output (high {self.output_tokens_high:,.0f}); "
                f"{self.calls_per_request:.2f} calls per request",
                f"expected ${self.expected_usd:.2f} (${self.expected_usd * per:.3f} per request)",
                f"high     ${self.high_usd:.2f} (${self.high_usd * per:.3f} per request: "
                f"{MAX_ATTEMPTS} attempts each)",
                f"worst    ${self.worst_usd:.2f} (${self.worst_usd * per:.3f} per request: "
                f"{MAX_ATTEMPTS} attempts x gateway repair, replies near max_tokens, "
                "fallback model)",
            ]
        )


def schema_chars(model: type[BaseModel] = RESPONSE_MODEL) -> int:
    from litellm.utils import type_to_response_format_param

    # the schema the Architect actually sends for this request
    return len(json.dumps(type_to_response_format_param(model)))


def spec_chars() -> float:
    """The size of a whole spec as the model writes it (the example specs, indented JSON)."""
    specs = [load_spec(p) for p in sorted(EXAMPLE_SPECS.glob("*.yaml"))]
    return statistics.mean(len(json.dumps(s.model_dump(mode="json"), indent=1)) for s in specs)


def _prices(prompt_id: str = GENERATE) -> tuple[dict[str, Any], dict[str, Any], int]:
    """(primary model prices, the most expensive link's prices, the role's max_tokens) of the
    model role that `prompt_id` asks for (AI-20: the writers have their own role)."""
    config = load_config()
    role = config.role(load_prompt(prompt_id).meta.model_role)
    infos = [i for i in (config.info_for(m) for m in (role.model, *role.fallbacks)) if i]
    primary = config.info_for(role.model)
    if not primary or not infos:
        raise LookupError(f"no prices for {role.model}")
    worst = max(infos, key=lambda i: float(i["output_cost_per_token"]))
    return primary, worst, int(role.max_tokens or 0)


def _cost(info: dict[str, Any], tokens_in: float, tokens_out: float) -> float:
    return tokens_in * float(info["input_cost_per_token"]) + tokens_out * float(
        info["output_cost_per_token"]
    )


def measured_tokens(run_dir: Path, prefix: str = "architect/") -> tuple[float, float, float]:
    """(mean input tokens, mean output tokens, calls per request) from a run folder's call log:
    the calls whose prompt id starts with `prefix` that returned tokens, over the requests that
    got a line."""
    from evaluation.architect.runlog import RunLog

    log = RunLog(run_dir, {})
    calls = [
        c
        for c in log.calls()
        if str(c.get("prompt_id", "")).startswith(prefix) and c.get("input_tokens")
    ]
    requests = len({(r["set"], r["id"]) for r in log.rows()})
    if not calls or not requests:
        raise LookupError(f"{run_dir} has no {prefix} calls with tokens in its call log")
    return (
        statistics.mean(c["input_tokens"] for c in calls),
        statistics.mean(c.get("output_tokens") or 0 for c in calls),
        len(calls) / requests,
    )


def researched(items: Sequence[ArchitectItem]) -> list[Research]:
    """What `research` finds for each request with the configured retriever (no model call).
    A request whose retrieval fails is estimated without passages."""

    async def run() -> list[Research]:
        out = []
        for item in items:
            try:
                out.append(await research(item.analyzed))
            except ArchitectError:
                out.append(Research())
        return out

    return asyncio.run(run())


def _chars(prompt_id: str, inputs: dict[str, Any]) -> int:
    return sum(len(m["content"]) for m in load_prompt(prompt_id).render(inputs))


def writer_input_tokens(found: Research) -> tuple[float, float]:
    """(references call, triggers call) input tokens for a request with these passages: the
    example spec's first reference, with an even share of the passages as its evidence."""
    spec = example_spec("ai-engineer")
    ref = spec.knowledge.references[0]
    share = max(1, math.ceil(len(found.passages) / REFERENCES_ASSUMED))
    ref_chars = _chars(REFERENCES_PROMPT, reference_inputs(spec, ref, found.passages[:share]))
    trig_chars = _chars(TRIGGERS_PROMPT, trigger_inputs(spec))
    return (
        (ref_chars + schema_chars(ReferenceDraft)) / CHARS_PER_TOKEN,
        (trig_chars + schema_chars(DescriptionDraft)) / CHARS_PER_TOKEN,
    )


def estimate(
    items: Sequence[ArchitectItem], tokens_from: Path | None = None, *, writers: bool = False
) -> Estimate:
    primary, worst_info, max_tokens = _prices()
    spec = spec_chars()
    spec_tokens = spec / CHARS_PER_TOKEN
    found_all = researched(items)
    gen_in, rep_in = [], []
    for item, found in zip(items, found_all, strict=True):
        generate, repair = prompts_for(found)
        schema = schema_chars(response_model_for(found))
        g = _chars(generate, _generate_inputs(item.analyzed, (), found))
        r = _chars(repair, _repair_inputs(item.analyzed, {}, [], 2, found))
        gen_in.append((g + schema) / CHARS_PER_TOKEN)
        rep_in.append((r + schema + spec) / CHARS_PER_TOKEN)  # repair carries the previous spec
    out = spec_tokens + OUTPUT_ASSUMPTION["thinking_expected"]
    out_high = spec_tokens + OUTPUT_ASSUMPTION["thinking_high"]
    calls_per_request = CALLS_PER_REQUEST_ASSUMED
    basis = f"assumed output (thinking {OUTPUT_ASSUMPTION}), input measured"
    if tokens_from is not None:
        measured_in, out, calls_per_request = measured_tokens(tokens_from)
        out_high = out * 1.5  # a request that needs repairs writes the whole spec again
        scale = measured_in / statistics.mean(gen_in) if gen_in else 1.0
        gen_in = [x * scale for x in gen_in]
        rep_in = [x * scale for x in rep_in]
        basis = f"measured from {tokens_from}"
    expected = sum(calls_per_request * _cost(primary, g, out) for g in gen_in)
    high = sum(
        _cost(primary, g, out_high) + (MAX_ATTEMPTS - 1) * _cost(primary, r, out_high)
        for g, r in zip(gen_in, rep_in, strict=True)
    )

    def attempt_worst(tokens_in: float) -> float:
        # a reply just under max_tokens that fails the schema, then the gateway's repair call,
        # which carries that reply (a reply cut off AT max_tokens skips the repair: cheaper)
        return _cost(worst_info, tokens_in, max_tokens) + _cost(
            worst_info, tokens_in + max_tokens, max_tokens
        )

    worst = sum(
        attempt_worst(g) + (MAX_ATTEMPTS - 1) * attempt_worst(r)
        for g, r in zip(gen_in, rep_in, strict=True)
    )
    writer_note = None
    if writers:
        w_expected, w_high, w_worst, writer_note = _writers(found_all, tokens_from)
        expected, high, worst = expected + w_expected, high + w_high, worst + w_worst
    n = len(items)
    return Estimate(
        requests=n,
        basis=basis,
        input_tokens_per_call=statistics.mean(gen_in) if gen_in else 0.0,
        output_tokens_per_call=out,
        output_tokens_high=out_high,
        calls_per_request=calls_per_request,
        expected_usd=round(expected, 2),
        high_usd=round(high, 2),
        worst_usd=round(worst, 2),
        with_passages=sum(bool(f.passages) for f in found_all),
        writers=writer_note,
    )


def _attempt_worst(prompt_id: str, tokens_in: float) -> float:
    """One attempt at its worst on the most expensive link of the prompt's role: a reply just
    under max_tokens that fails the schema, then the gateway's repair call, which carries it."""
    _, worst_info, max_tokens = _prices(prompt_id)
    return _cost(worst_info, tokens_in, max_tokens) + _cost(
        worst_info, tokens_in + max_tokens, max_tokens
    )


def _writers(
    found_all: Sequence[Research], tokens_from: Path | None
) -> tuple[float, float, float, str]:
    """(expected, high, worst, a note) for the writers: on every request with passages (only a
    valid spec gets them, so this counts as if every spec were valid). Each writer is priced by
    its own prompt's model role (AI-20: `writer`, not the Architect's)."""
    ref_price, _, _ = _prices(REFERENCES_PROMPT)
    trig_price, _, _ = _prices(TRIGGERS_PROMPT)
    ref_out, ref_high = (float(x) for x in WRITER_OUTPUT_ASSUMPTION["references"])
    trig_out, trig_high = (float(x) for x in WRITER_OUTPUT_ASSUMPTION["triggers"])
    ref_calls = REFERENCES_ASSUMED * WRITER_CALLS_ASSUMED
    trig_calls = WRITER_CALLS_ASSUMED
    basis = "assumed"
    scale_ref = scale_trig = None
    if tokens_from is not None:
        try:
            m_in, ref_out, ref_calls = measured_tokens(tokens_from, REFERENCES_PROMPT)
            t_in, trig_out, trig_calls = measured_tokens(tokens_from, TRIGGERS_PROMPT)
            ref_high, trig_high = ref_out * 2, trig_out * 2
            scale_ref, scale_trig = m_in, t_in
            basis = f"measured from {tokens_from}"
        except LookupError:
            pass  # a pilot without the writers: keep the assumptions
    expected = high = worst = 0.0
    cited = [f for f in found_all if f.passages]
    for found in cited:
        ref_in, trig_in = writer_input_tokens(found)
        ref_in = scale_ref if scale_ref is not None else ref_in
        trig_in = scale_trig if scale_trig is not None else trig_in
        expected += ref_calls * _cost(ref_price, ref_in, ref_out)
        expected += trig_calls * _cost(trig_price, trig_in, trig_out)
        # high: REFERENCES_HIGH references, each written and repaired; the triggers too
        high += REFERENCES_HIGH * 2 * _cost(ref_price, ref_in + ref_high, ref_high)
        high += 2 * _cost(trig_price, trig_in + trig_high, trig_high)
        worst += REFERENCES_HIGH * 2 * _attempt_worst(REFERENCES_PROMPT, ref_in)
        worst += 2 * _attempt_worst(TRIGGERS_PROMPT, trig_in)
    note = (
        f"{len(cited)} specs x ({ref_calls:.1f} references calls, {ref_out:,.0f} output tokens "
        f"each, + {trig_calls:.1f} triggers calls, {trig_out:,.0f} each); {basis}"
    )
    return expected, high, worst, note


__all__ = ["CALIBRATION", "CHARS_PER_TOKEN", "Estimate", "estimate", "measured_tokens"]

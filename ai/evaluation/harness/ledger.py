"""The harness's hard spend cap (--max-cost) and which model answered each call.

Every model call of `run` and `calibrate` goes through `CallLedger.complete`:

- Before the call, the ledger refuses it (BudgetExceeded, no call made) when the spend so far
  plus the projected cost of the calls in flight and this one would pass the cap. A call's
  projected cost is the most expensive call of this run so far (all attempts of one `complete`:
  retries, repairs and fallbacks). Once it refuses, it refuses every later call, so the run stops
  cleanly: the calls already made are kept and the rest are reported as `budget_exceeded`.
- While the call runs, the gateway's skill budget (`skill_run`, same cap) is checked before
  every attempt, so a retry or a fallback cannot start once the spend has reached the cap.
- After the call, its CallRecords say which model answered (the one attempt with status "ok")
  and its position in the role's chain (0 = the configured model; 1+ = a fallback, e.g. Opus).

What the cap cannot do: the first calls of a run have no projection (nothing has been spent
yet), and a call can cost more than any before it. Both can overrun the cap by at most the calls
in flight at that moment. A call whose cost is unknown (an unpriced model) stops a capped run,
because the cap can no longer be held.
"""

import math
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel

from core.llm import BudgetExceeded, CallRecord, complete, record_calls, skill_run

T = TypeVar("T", bound=BaseModel)

SKILL_RUN_ID = "ai-16-harness"


def check_max_cost(max_cost_usd: float | None, *, live: bool) -> None:
    """Refuse a live run without a cap, and a cap that is not a positive finite amount."""
    if max_cost_usd is None:
        if live:
            raise ValueError("a live run needs --max-cost (a USD spend cap); refusing to start")
        return
    if not math.isfinite(max_cost_usd) or max_cost_usd <= 0:
        raise ValueError("--max-cost must be a finite number greater than zero")


@dataclass(frozen=True)
class CallTrace:
    """One `complete`: the model that answered it (None: no model answered, or the gateway
    logged nothing), its position in the role's chain, how many attempts it took and their cost."""

    model: str | None
    fallback: int | None
    attempts: int
    cost_usd: float

    def as_json(self) -> dict[str, Any]:
        return {"model": self.model, "fallback": self.fallback}


def trace_of(records: Sequence[CallRecord]) -> CallTrace:
    answered = [record for record in records if record.status == "ok"]
    last = answered[-1] if answered else None
    return CallTrace(
        model=last.model if last else None,
        fallback=last.fallback if last else None,
        attempts=len(records),
        cost_usd=sum(record.cost_usd or 0.0 for record in records),
    )


@dataclass
class CallLedger:
    max_cost_usd: float | None = None
    spent_usd: float = 0.0  # every attempt of every finished call
    largest_call_usd: float = 0.0
    in_flight: int = 0
    stop_reason: str | None = None
    unpriced_calls: int = 0
    answered: dict[str, Counter[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        check_max_cost(self.max_cost_usd, live=False)

    @property
    def stopped(self) -> bool:
        return self.stop_reason is not None

    @contextmanager
    def capped(self) -> Iterator[None]:
        """The block the run's calls are made in: with a cap, the gateway's skill budget too."""
        context = (
            nullcontext()
            if self.max_cost_usd is None
            else skill_run(SKILL_RUN_ID, budget_usd=self.max_cost_usd)
        )
        with context:
            yield

    def admit(self) -> None:
        """Raise BudgetExceeded instead of letting the next call start."""
        if self.max_cost_usd is None:
            return
        if self.stop_reason is None:
            if self.unpriced_calls:
                self.stop_reason = "a call's cost is unknown (unpriced model)"
            else:
                projected = self.spent_usd + (self.in_flight + 1) * self.largest_call_usd
                if self.spent_usd >= self.max_cost_usd or projected > self.max_cost_usd:
                    self.stop_reason = (
                        f"the next call would pass the ${self.max_cost_usd:.2f} cap "
                        f"(${self.spent_usd:.4f} spent, ${projected:.4f} projected)"
                    )
        if self.stop_reason is not None:
            raise BudgetExceeded(f"spend cap: {self.stop_reason}")

    def finished(self, label: str, records: Sequence[CallRecord]) -> CallTrace:
        trace = trace_of(records)
        self.spent_usd += trace.cost_usd
        self.largest_call_usd = max(self.largest_call_usd, trace.cost_usd)
        self.unpriced_calls += sum(
            record.status == "ok" and record.cost_usd is None for record in records
        )
        if trace.model is not None:
            self.answered.setdefault(label, Counter())[trace.model] += 1
        return trace

    async def complete(
        self,
        label: str,
        prompt_id: str,
        inputs: Mapping[str, Any],
        output_model: type[T],
        *,
        model_role: str | None = None,
    ) -> tuple[T, CallTrace]:
        """`core.llm.complete` under the cap, with the model that answered. `label` groups the
        call in the report ("answer", "judge"); `model_role` overrides the prompt's role."""
        self.admit()
        self.in_flight += 1
        records: list[CallRecord] = []
        try:
            with record_calls() as records:
                result = await complete(prompt_id, inputs, output_model, model_role=model_role)
        except BudgetExceeded:
            # the gateway's skill budget refused an attempt of this call (a retry, a fallback, or
            # the first one after calls in flight brought the spend to the cap)
            if self.stop_reason is None:
                self.stop_reason = "the spend reached the cap before an attempt of a call"
            raise
        finally:
            self.in_flight -= 1
            trace = self.finished(label, records)
        return result, trace

    def spend(self) -> dict[str, Any]:
        return {
            "max_cost_usd": self.max_cost_usd,
            "spent_usd": round(self.spent_usd, 6),
            "stopped_at_cap": self.stopped,
            "stop_reason": self.stop_reason,
        }

    def models_answered(self) -> dict[str, dict[str, int]]:
        return {label: dict(sorted(counts.items())) for label, counts in self.answered.items()}

"""FakePipeline: the AI pipeline contract without any model calls, for backend tests (BE-07).

    fake = FakePipeline()                                  # every step returns "ok"
    fake.set("design", "failed", error_code="invalid_spec")
    fake.set("analyze", "blocked", user_message="We can't create this skill. ...")

By default it returns the example AnalyzedRequests and SkillSpecs from ai/examples/, and emits
the same progress events as the real pipeline. An ok design also returns a reference file for
every reference of its spec (example_reference_files: a canned page that names the reference's
sources and says no model was called), as the real design step does. Like the real one, the
default analysis holds the request it was given: analyze's is the text (stripped), clarify's
keeps the analyzed request's.
Every call is recorded in `fake.calls`.
It applies the real input rules first (interface.py): blank or over-4000-character text, or
answers to questions that weren't asked, give `failed` / "invalid_request" whatever is scripted.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.analysis import AnalyzedRequest, Answer
from core.pipeline.interface import (
    OnProgress,
    ProgressEvent,
    StepName,
    StepResult,
    StepStatus,
    Usage,
    check_text,
    closing_event,
    prepare_answers,
)
from core.spec import SkillSpec, Target, load_spec

AI_ROOT = Path(__file__).resolve().parents[2]


def example_reference_files(spec: SkillSpec) -> dict[str, str]:
    """A canned file for every reference of `spec` ({references/<id>.md: Markdown}), as the real
    design step returns them (StepResult.reference_files). No model is called, so a file holds
    no claims: its title, a line that says it is an example, and the reference's sources."""
    sources = {s.id: s for s in spec.sources}
    files: dict[str, str] = {}
    for ref in spec.knowledge.references:
        lines = [
            f"# {ref.title or ref.id}",
            "",
            "Example reference file from the fake pipeline: no model was called.",
            "",
            "## Sources",
            "",
        ]
        cited = [sources[s] for s in ref.sources if s in sources]
        lines += [f"{n}. {s.title or s.url}. <{s.url}>" for n, s in enumerate(cited, 1)]
        files[ref.file] = "\n".join(lines) + "\n"
    return files


def example_request(name: str = "ai-engineer") -> AnalyzedRequest:
    path = AI_ROOT / "examples" / "analyzed-request" / f"{name}.json"
    return AnalyzedRequest.model_validate_json(path.read_text(encoding="utf-8"))


def example_spec(name: str = "ai-engineer") -> SkillSpec:
    return load_spec(AI_ROOT / "examples" / "skillspec" / f"{name}.yaml")


@dataclass
class _Script:
    status: StepStatus
    value: Any = None
    user_message: str | None = None
    error_code: str | None = None


@dataclass
class FakePipeline:
    calls: list[tuple[StepName, dict[str, Any]]] = field(default_factory=list)
    _scripts: dict[str, _Script] = field(default_factory=dict, repr=False)

    def set(
        self,
        step: StepName,
        status: StepStatus,
        *,
        value: Any = None,
        user_message: str | None = None,
        error_code: str | None = None,
    ) -> None:
        """Make `step` return this status from now on (value defaults to the examples)."""
        self._scripts[step] = _Script(status, value, user_message, error_code)

    def _answer(self, step: StepName, default: Any) -> StepResult[Any]:
        script = self._scripts.get(step, _Script("ok"))
        value = script.value
        if value is None and script.status in ("ok", "needs_input"):
            value = default
        return StepResult[Any](
            step=step,
            status=script.status,
            value=value,
            user_message=script.user_message,
            error_code=script.error_code,
            usage=Usage(),
        )

    async def analyze(
        self, text: str, *, selected_targets: Sequence[Target] = ()
    ) -> StepResult[AnalyzedRequest]:
        self.calls.append(("analyze", {"text": text, "selected_targets": list(selected_targets)}))
        invalid = check_text(text)
        if invalid is not None:
            return invalid
        script = self._scripts.get("analyze")
        default = example_request(
            "marketing-strategist" if script and script.status == "needs_input" else "ai-engineer"
        )
        if script and script.status == "needs_input" and script.value is None:
            default = _unanswered(default)
        return self._answer("analyze", _with_request(default, text))

    async def clarify(
        self, analyzed: AnalyzedRequest, answers: Sequence[Answer]
    ) -> StepResult[AnalyzedRequest]:
        self.calls.append(("clarify", {"analyzed": analyzed, "answers": list(answers)}))
        _, invalid = prepare_answers(analyzed, answers)
        if invalid is not None:
            return invalid
        return self._answer(
            "clarify", _with_request(example_request("marketing-strategist"), analyzed.request)
        )

    async def design(
        self,
        analyzed: AnalyzedRequest,
        *,
        existing_names: Collection[str] = (),
        on_progress: OnProgress | None = None,
    ) -> StepResult[SkillSpec]:
        self.calls.append(
            ("design", {"analyzed": analyzed, "existing_names": list(existing_names)})
        )
        result = self._answer("design", example_spec("ai-engineer"))
        if result.status == "ok" and isinstance(result.value, SkillSpec):
            files = example_reference_files(result.value)
            result = result.model_copy(update={"reference_files": files})
        if on_progress:
            on_progress(
                ProgressEvent(step="design", stage="started", message="Starting the skill design")
            )
            on_progress(
                ProgressEvent(
                    step="design",
                    stage="attempt",
                    attempt=1,
                    message="Designing the skill (attempt 1)",
                )
            )
            stage, message = closing_event(result.status, result.error_code)  # as the real one
            on_progress(ProgressEvent(step="design", stage=stage, attempt=1, message=message))
        return result


def _unanswered(analyzed: AnalyzedRequest) -> AnalyzedRequest:
    """The clarified example, turned back into its first-pass form (questions, no answers)."""
    data = analyzed.model_dump(mode="json")
    data.update(needs_clarification=True, answers=[])
    return AnalyzedRequest.model_validate(data)


def _with_request(analyzed: AnalyzedRequest, text: str) -> AnalyzedRequest:
    """The example with `request` set to the text the caller gave, validated (so stripped) as
    the real analyzer's is: Backend refuses an analysis whose request isn't the one it sent."""
    data = analyzed.model_dump(mode="json")
    data.update(request=text)
    return AnalyzedRequest.model_validate(data)

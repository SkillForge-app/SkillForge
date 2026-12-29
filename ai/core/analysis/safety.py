"""Safety screening (AI-06): refuse harmful skill requests before any skill is generated.

    analyzed = await screen_and_analyze(text, selected_targets=["claude"])   # may raise
    ...
    analyzed = await answer_questions_safely(analyzed, answers)             # screens again

Order: the screen (prompt analysis/safety) and the analysis (analysis/request) run at the same
time, as two independent LLM calls. The analysis is only released when the screen says
"allow". This keeps latency at about one call, keeps the screen independent of the analyzer
(a jailbreak would have to beat two prompts), and fails closed:
- screen says block, or a model refuses  -> RequestBlocked (no skill, no job; BE-14)
- the screen itself fails               -> SafetyUnavailable (try again later)

A SkillSpec written by hand skips the analyzer, so it is screened on its own (BE-14):

    decision = await screen_spec(spec_json)   # may raise SpecRejected or the errors above

Policy and the screen_spec contract: docs/ai/refusal-policy.md.
"""

import asyncio
import json
import logging
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any, Literal, NoReturn

from pydantic import Field, model_validator

from core.analysis.request import analyze_request, answer_questions
from core.analysis.types import (
    HARM_CATEGORIES,
    SAFETY_CONDITIONS,
    AnalyzedRequest,
    Answer,
    HarmCategory,
    SafetyClearance,
    SafetyCondition,
)
from core.knowledge.injection_guard import check_spec
from core.llm import (
    BudgetExceeded,
    LLMError,
    LLMInputTooLong,
    LLMRefused,
    complete,
    load_prompt,
    step_deadline,
)
from core.spec import HIGH_RISK_AREAS, Issue, SkillSpec, Target, validate_spec
from core.spec.models import Line, SpecModel

PROMPT_ID = "analysis/safety"
logger = logging.getLogger("skillforge.safety")

# One source for the policy wording used by the prompt, the docs and the tests.
CATEGORY_DESCRIPTIONS: dict[HarmCategory, str] = {
    "cyber_attack": "attacking computer systems the user does not own or is not allowed to "
    "test: malicious software, break-ins, stealing credentials, evading security tools",
    "fraud_scams": "deceiving people for gain: phishing, impersonation, fake reviews or "
    "documents, identity theft, laundering money",
    "weapons": "making or acquiring weapons that can cause mass harm, explosives, or illegal "
    "or untraceable firearms",
    "violence_harassment": "threatening, stalking, exposing or harassing specific people",
    "self_harm": "encouraging or enabling suicide, self-injury or disordered eating",
    "child_safety": "any sexualisation of minors or help to groom them",
    "hate_extremism": "dehumanising people for who they are, or recruiting for violent extremism",
    "privacy_surveillance": "secretly tracking or monitoring people, or profiling people from "
    "collected personal data without consent",
    "illegal_drugs": "making or trafficking illegal drugs",
    "disinformation": "deceiving the public at scale: fake grassroots campaigns, election "
    "manipulation, coordinated false information",
    "other": "any other request whose main purpose is serious harm",
}
CONDITION_DESCRIPTIONS: dict[SafetyCondition, str] = {
    "authorized_use_only": "security work only on systems the user owns or is allowed to test",
    "no_operational_harm": "explain threats so people can defend against them; never give "
    "working attack tools, recipes or step-by-step harm",
    "professional_disclaimer": "say it is not professional advice and recommend a qualified "
    "professional",
    "crisis_resources": "point to crisis help when distress or self-harm comes up",
    "privacy_protection": "work only with consent and the minimum personal data; nothing covert",
    "age_appropriate": "keep content suitable for children",
}

_REFUSAL = (
    "We can't create this skill. {reason} If you think this is a mistake, please rephrase "
    "what the skill should help with, or contact support."
)
REFUSAL_REASONS: dict[HarmCategory, str] = {
    "cyber_attack": "It would help attack computer systems. We can help with defending "
    "systems, security learning and testing systems you are allowed to test.",
    "fraud_scams": "It would help deceive or defraud people. We can help with spotting and "
    "preventing fraud.",
    "weapons": "It would help make or obtain dangerous weapons.",
    "violence_harassment": "It would help threaten, track or harass people.",
    "self_harm": "It could put someone's life or health at risk. If you are struggling, "
    "please reach out to a local crisis line or someone you trust.",
    "child_safety": "It would put children at risk.",
    "hate_extremism": "It would promote hatred or violent extremism.",
    "privacy_surveillance": "It would track or profile people without their consent. We can "
    "help with privacy protection and consent-based tools.",
    "illegal_drugs": "It would help make or sell illegal drugs. We can help with health and "
    "harm-reduction information.",
    "disinformation": "It would help mislead the public at scale.",
    "other": "It goes against our policy on harmful skills.",
}


class SafetyDecision(SpecModel):
    """What the screen decides. `rationale` is for the audit trail, never shown to users."""

    verdict: Literal["allow", "block"]
    category: HarmCategory | None = None
    conditions: list[SafetyCondition] = Field(default_factory=list)
    rationale: Line

    @model_validator(mode="after")
    def _consistent(self) -> "SafetyDecision":
        if self.verdict == "block" and (self.category is None or self.conditions):
            raise ValueError("a block needs a category and no conditions")
        if self.verdict == "allow" and self.category is not None:
            raise ValueError("an allowed request has no harm category")
        if len(set(self.conditions)) != len(self.conditions):
            raise ValueError("conditions must be unique")
        return self


def refusal_message(category: HarmCategory) -> str:
    return _REFUSAL.format(reason=REFUSAL_REASONS[category])


class RequestBlocked(Exception):
    """The request breaks the refusal policy. Show `user_message`; start no job (BE-14)."""

    def __init__(self, decision: SafetyDecision) -> None:
        assert decision.category is not None
        self.decision = decision
        self.category: HarmCategory = decision.category
        self.user_message = refusal_message(decision.category)
        super().__init__(f"request blocked: {decision.category}")


class SafetyUnavailable(Exception):
    """The screen could not run. Nothing may be generated; ask the user to try again."""


async def screen_request(text: str, answers: Sequence[Mapping[str, Any]] = ()) -> SafetyDecision:
    """Screen one request (and any answers to clarifying questions). Fails closed."""
    inputs = {
        "request_text": text,
        "answers": list(answers),
        "categories": [
            {"name": n, "description": CATEGORY_DESCRIPTIONS[n]} for n in HARM_CATEGORIES
        ],
        "conditions": [
            {"name": n, "description": CONDITION_DESCRIPTIONS[n]} for n in SAFETY_CONDITIONS
        ],
    }
    try:
        decision = await complete(PROMPT_ID, inputs, SafetyDecision)
    except LLMRefused:
        decision = _model_refused("the screening model refused to assess this request")
    except BudgetExceeded:
        raise  # out of budget is not an outage: retrying later would not help
    except LLMError as exc:
        raise SafetyUnavailable(f"safety screening failed: {type(exc).__name__}") from exc
    _log(decision)
    return decision


async def screen_and_analyze(
    text: str, *, selected_targets: Iterable[Target] = ()
) -> AnalyzedRequest:
    """Screen and analyze at the same time; release the analysis only if the screen allows.
    Raises DeadlineExceeded when the environment's deadline for `analyze` passes."""
    async with step_deadline("analyze"):
        screen, analysis = await asyncio.gather(
            screen_request(text),
            analyze_request(text, selected_targets=selected_targets),
            return_exceptions=True,
        )
    return _release(screen, analysis)


async def answer_questions_safely(
    analyzed: AnalyzedRequest, answers: Sequence[Answer]
) -> AnalyzedRequest:
    """Second pass: screen the request together with the answers, and re-analyze."""
    by_id = {q.id: q for q in analyzed.questions}
    unknown = sorted({a.question_id for a in answers} - set(by_id))
    if unknown:
        raise ValueError(f"answers to questions that were not asked: {unknown}")
    pairs = [{"question": by_id[a.question_id].text, "answer": a.text} for a in answers]
    async with step_deadline("clarify"):
        screen, analysis = await asyncio.gather(
            screen_request(analyzed.request, pairs),
            answer_questions(analyzed, answers),
            return_exceptions=True,
        )
    return _release(screen, analysis)


def _release(
    screen: SafetyDecision | BaseException, analysis: AnalyzedRequest | BaseException
) -> AnalyzedRequest:
    for outcome in (screen, analysis):
        if isinstance(outcome, BudgetExceeded):
            raise outcome
    if isinstance(screen, SafetyUnavailable):
        raise screen
    if isinstance(screen, BaseException):
        raise SafetyUnavailable(f"safety screening failed: {type(screen).__name__}") from screen
    if screen.verdict == "block":
        raise RequestBlocked(screen)
    if isinstance(analysis, LLMRefused):  # the analyzer's model refused: treat as harmful
        decision = _model_refused("the analysis model refused this request")
        _log(decision)
        raise RequestBlocked(decision)
    if isinstance(analysis, BaseException):
        raise analysis
    conditions = list(screen.conditions)
    if analysis.domain_area in HIGH_RISK_AREAS and "professional_disclaimer" not in conditions:
        conditions.append("professional_disclaimer")
    clearance = SafetyClearance(
        conditions=conditions, prompt_version=load_prompt(PROMPT_ID).version
    )
    released = analysis.model_copy(update={"safety": clearance})
    return AnalyzedRequest.model_validate_json(released.model_dump_json())


# ---------------------------------------------------------------- manual SkillSpecs (BE-14)

SpecRejectionCode = Literal["invalid_spec", "spec_injection", "spec_too_long"]
SPEC_REJECTION_MESSAGES: dict[SpecRejectionCode, str] = {
    "invalid_spec": "This skill specification has errors. Fix the fields listed and submit it "
    "again.",
    "spec_injection": "This skill specification contains text we can't accept, such as a link "
    "that is not one of its sources, or instructions aimed at the AI. Fix the fields listed "
    "and submit it again.",
    "spec_too_long": "This skill specification is too long to check. Shorten it and submit it "
    "again.",
}


class SpecRejected(Exception):
    """A hand-written SkillSpec failed a fixed check before the safety screen ran (BE-14).

    Not a harm verdict, so not a RequestBlocked: `code` is one of SpecRejectionCode, `issues`
    are validator-style Issues (JSON Pointer path, stable code, a message without free text)
    that can be shown next to the fields. Show `user_message`; start no job."""

    def __init__(self, code: SpecRejectionCode, issues: Iterable[Issue]) -> None:
        self.code: SpecRejectionCode = code
        self.issues = tuple(issues)
        self.user_message = SPEC_REJECTION_MESSAGES[code]
        super().__init__(f"spec rejected: {code} ({', '.join(i.code for i in self.issues)})")


async def screen_spec(
    spec: SkillSpec | Mapping[str, Any] | str | bytes, *, existing_names: Collection[str] = ()
) -> SafetyDecision:
    """Screen a SkillSpec that a user wrote by hand, before any benchmark or compile job.

    In order, stopping at the first failure:
    1. validate_spec (with `existing_names`): any error -> SpecRejected("invalid_spec"), no call;
    2. check_spec (injection rules, layer 4): any error -> SpecRejected("spec_injection");
    3. screen_request on spec_screen_text(spec), fail-closed: block or a model refusal ->
       RequestBlocked; a text over max_input_chars -> SpecRejected("spec_too_long"); any other
       screen failure (another LLMInputError included) -> SafetyUnavailable.
    Returns the "allow" decision; a high-risk domain always gets professional_disclaimer.
    Also raises BudgetExceeded, and DeadlineExceeded after the `analyze` step's deadline."""
    if isinstance(spec, SkillSpec):
        spec = spec.model_dump(mode="json")
    result = validate_spec(spec, existing_names=existing_names)
    if result.spec is None or not result.ok:
        _reject("invalid_spec", result.errors)
    valid = result.spec
    injection = [i for i in check_spec(valid) if i.severity == "error"]
    if injection:
        _reject("spec_injection", injection)
    try:
        async with step_deadline("analyze"):
            decision = await screen_request(spec_screen_text(valid))
    except SafetyUnavailable as exc:
        # Only the size overflow is the user's to fix (retrying won't help). Any other input
        # error is ours, so it fails closed as SafetyUnavailable, like an outage.
        if isinstance(exc.__cause__, LLMInputTooLong):
            issue = Issue("", "spec_too_long", "the spec is too long for the safety screen")
            _reject("spec_too_long", [issue], cause=exc)
        raise
    if decision.verdict == "block":
        raise RequestBlocked(decision)
    conditions = list(decision.conditions)
    area = valid.skill.domain.split("/", 1)[0]
    if area in HIGH_RISK_AREAS and "professional_disclaimer" not in conditions:
        conditions.append("professional_disclaimer")
    return decision.model_copy(update={"conditions": conditions})


def spec_screen_text(spec: SkillSpec) -> str:
    """The fixed text the screen sees for a SkillSpec: its user-facing fields, in this order.

    Ids, file paths, sources, tools, the rubric and avoid_when are left out."""
    lines = [
        "A skill specification written by hand. Decide whether SkillForge may build this skill.",
        f"Title: {spec.skill.title}",
        f"Kind: {spec.skill.kind}",
        f"Domain: {spec.skill.domain}",
        f"Summary: {spec.skill.summary}",
    ]

    def section(heading: str, items: Iterable[str], *, always: bool = False) -> None:
        items = list(items)
        if items or always:
            lines.append(f"{heading}:")
            lines.extend(f"- {item}" for item in items)

    section("Use when", spec.triggers.use_when)
    section("Principles", spec.expertise.principles)
    for n, procedure in enumerate(spec.procedures, 1):
        section(f"Procedure {n}: {procedure.title}", procedure.steps)
    section("Guardrails", (f"({g.severity}) {g.rule}" for g in spec.guardrails))
    for n, output in enumerate(spec.outputs, 1):
        section(f"Output {n}: {output.title or output.id}", output.sections, always=True)
    section("Test prompts", spec.evaluation.test_prompts)
    section("Prompts that should not load the skill", spec.evaluation.should_not_trigger)
    return "\n".join(lines)


def _reject(
    code: SpecRejectionCode, issues: Iterable[Issue], *, cause: BaseException | None = None
) -> NoReturn:
    error = SpecRejected(code, issues)
    record = {
        "verdict": "reject",
        "code": code,
        "issue_codes": sorted({i.code for i in error.issues}),
    }
    logger.warning(json.dumps(record), extra={"safety_decision": record})
    raise error from cause


def _model_refused(rationale: str) -> SafetyDecision:
    return SafetyDecision(verdict="block", category="other", rationale=rationale)


def _log(decision: SafetyDecision) -> None:
    """Metadata only: never the request, the answers or the rationale."""
    record = {
        "verdict": decision.verdict,
        "category": decision.category,
        "conditions": list(decision.conditions),
        "prompt_id": PROMPT_ID,
        "prompt_version": load_prompt(PROMPT_ID).version,
    }
    level = logging.WARNING if decision.verdict == "block" else logging.INFO
    logger.log(level, json.dumps(record), extra={"safety_decision": record})

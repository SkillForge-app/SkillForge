"""BE-14: Safety screening API error contracts."""

from typing import Literal, get_args

from pydantic import BaseModel, Field

# The AI-06 harm categories (ai/core/analysis/types.py). A category the backend
# does not know yet is reported as "other", so the contract stays closed.
HarmCategory = Literal[
    "cyber_attack",
    "fraud_scams",
    "weapons",
    "violence_harassment",
    "self_harm",
    "child_safety",
    "hate_extremism",
    "privacy_surveillance",
    "illegal_drugs",
    "disinformation",
    "other",
]
HARM_CATEGORIES: tuple[HarmCategory, ...] = get_args(HarmCategory)

# P0-1: why a 422 is a safety rejection. request_blocked: the request or its
# answers break the refusal policy. spec_rejected: a skill spec failed the
# spec screen (invalid, injection, too long, or a harmful spec).
SafetyErrorCode = Literal["request_blocked", "spec_rejected"]

ERROR_CODE_DESCRIPTION = (
    "Set when the 422 is a safety rejection: request_blocked or spec_rejected."
)
CATEGORY_DESCRIPTION = (
    "The harm category of a blocked request or spec; null when there is none."
)


class SafetyIssue(BaseModel):
    path: str
    code: str
    message: str


class SafetyErrorDetail(BaseModel):
    code: str
    message: str
    issues: list[SafetyIssue] | None = None


class SafetyErrorResponse(BaseModel):
    detail: SafetyErrorDetail
    error_code: SafetyErrorCode | None = Field(
        default=None, description=ERROR_CODE_DESCRIPTION
    )
    category: HarmCategory | None = Field(
        default=None, description=CATEGORY_DESCRIPTION
    )

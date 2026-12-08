"""BE-14: Safety screening API error contracts."""

from pydantic import BaseModel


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

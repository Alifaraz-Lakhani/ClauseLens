from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Clause(Model):
    id: str
    number: str
    text: str


class Rule(Model):
    id: str
    text: str


class Severity(StrEnum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"
    UNASSESSED = "Unassessed"


class Confidence(StrEnum):
    VERIFIED = "Deterministically verified"
    SUPPORTED = "Evidence supported"
    REVIEW = "Needs verification"


class Decision(StrEnum):
    PENDING = "Pending"
    ACCEPTED = "Accepted"
    REJECTED = "Rejected"
    REVIEW = "Needs review"


class CheckState(StrEnum):
    PASSED = "Passed"
    FAILED = "Failed"
    REVIEW = "Needs review"


class Check(Model):
    name: str
    state: CheckState
    detail: str


class Observation(Model):
    clause_id: str = Field(min_length=1, max_length=32)
    rule_id: str = Field(min_length=1, max_length=32)
    clause_quote: str = Field(min_length=1, max_length=4500)
    rule_quote: str = Field(min_length=1, max_length=1500)
    disposition: Literal["deviation", "uncertain", "aligned"]
    severity: Severity
    risk: str = Field(min_length=1, max_length=800)


class Detection(Model):
    reviewed_clause_ids: list[str] = Field(max_length=40)
    observations: list[Observation] = Field(max_length=150)


class Draft(Model):
    clause_id: str = Field(min_length=1, max_length=32)
    replacement: str = Field(max_length=9000)
    unresolved: str = Field(max_length=1000)


class Drafts(Model):
    drafts: list[Draft] = Field(max_length=40)


class Finding(Model):
    clause_id: str | None = None
    rule_id: str | None = None
    clause_quote: str = ""
    rule_quote: str = ""
    risk: str
    severity: Severity = Severity.UNASSESSED
    confidence: Confidence
    checks: list[Check]
    draft_eligible: bool = False


class ReviewerRevision(Model):
    ai_language: str
    ai_checks: list[Check]
    template: str
    inputs: dict[str, str]
    note: str


class ClauseReview(Model):
    clause: Clause
    findings: list[Finding] = Field(default_factory=list)
    aligned_checks: list[Check] = Field(default_factory=list)
    replacement: str = ""
    draft_checks: list[Check] = Field(default_factory=list)
    decision: Decision = Decision.PENDING
    revision: ReviewerRevision | None = None


class Stage(Model):
    label: str
    detail: str
    state: Literal["Complete", "Attention", "Skipped"]


class Run(Model):
    contract_name: str
    playbook_name: str
    model: str
    rules: list[Rule]
    reviews: list[ClauseReview]
    coverage: list[Finding] = Field(default_factory=list)
    stages: list[Stage] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)

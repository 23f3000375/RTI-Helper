from __future__ import annotations
from datetime import date
from typing import Literal
from pydantic import BaseModel, Field


class Facts(BaseModel):
    problem_summary: str = ""
    state: str | None = None
    city: str | None = None
    department_hint: str | None = None
    time_period: str | None = None
    life_or_liberty: bool = False
    bpl: bool = False
    missing: list[str] = Field(default_factory=list)  # at most 2 become clarifying questions


class InfoRequest(BaseModel):
    question: str
    records_sought: str = ""
    period: str | None = None


class Reframe(BaseModel):
    topic: str = ""                      # short subject, e.g. 'Repair of road at Anna Nagar 4th Street'
    is_rti_suitable: bool = True
    reason_if_not: str | None = None
    suggested_alternative: str | None = None
    requests: list[InfoRequest] = Field(default_factory=list)


class AnalyzeOut(BaseModel):             # what the single LLM `analyze` call returns
    facts: Facts
    reframe: Reframe


class Authority(BaseModel):
    id: str
    name: str
    level: Literal["central", "state", "local"]
    state: str | None = None
    category: str = ""
    keywords: list[str] = Field(default_factory=list)
    pio_designation: str = "Public Information Officer"
    faa_designation: str = "First Appellate Authority"
    portal_url: str | None = None
    address: str | None = None
    verified: bool = False
    notes: str = ""


class AuthorityChoice(BaseModel):
    authority_id: str                    # id from authorities.json or 'UNSURE'
    confidence: float = 0.0
    why: str = ""
    candidates: list[str] = Field(default_factory=list)
    method: Literal["retrieval", "llm", "none"] = "none"


class RerankOut(BaseModel):
    authority_id: str
    confidence: float
    why: str


class Check(BaseModel):
    rule: str
    passed: bool
    detail: str = ""
    severity: Literal["hard", "soft"] = "hard"


class ValidationReport(BaseModel):
    checks: list[Check]
    all_passed: bool                     # hard rules only
    warnings: int = 0                    # failed soft rules


class Draft(BaseModel):
    subject: str
    body_text: str
    word_count: int
    placeholders: list[str] = Field(default_factory=list)


class Deadlines(BaseModel):
    filed_on: date
    reply_due: date
    first_appeal_by: date
    note: str = ""


class FixOut(BaseModel):                 # LLM retry output
    questions: list[str]

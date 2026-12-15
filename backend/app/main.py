import os
from datetime import date
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field

try:
    from slowapi import Limiter, _rate_limit_exceeded_handler
    from slowapi.errors import RateLimitExceeded
    _HAS_SLOWAPI = True
except ImportError:  # pragma: no cover - clean fallback when slowapi is absent
    _HAS_SLOWAPI = False

    class Limiter:  # type: ignore[no-redef]
        def __init__(self, key_func=None):
            pass

        def limit(self, _rule: str):
            def _decorator(fn):
                return fn
            return _decorator

# Load backend/.env before constructing the provider pool. Provider keys stay server-side.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from . import kb, trace as trace_store
from .deadlines import compute, to_ics
from .export import letter_to_docx
from .nodes.appeal import AppealClassification, OutcomeType, build_first_appeal, classify_outcome
from .nodes.route import route as route_node
from .orchestrator import Orchestrator, AnalyzeResponse
from .redact import redact
from .schemas import Deadlines, Draft, Facts, Reframe, ValidationReport, AuthorityChoice, Authority


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")


limiter = Limiter(key_func=client_ip)
app = FastAPI(title="RTI-Helper API", version="1.0.0")
if _HAS_SLOWAPI:
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)
orch = Orchestrator()
STATES = {"tamil_nadu", "karnataka", "maharashtra", "delhi", "other"}


class AnalyzeIn(BaseModel):
    text: str = Field("", max_length=2000)
    state: str = "tamil_nadu"
    playbook_id: str | None = None


class RouteIn(BaseModel):
    facts: Facts
    reframe: Reframe
    state: str = "tamil_nadu"
    playbook_id: str | None = None


class RouteOut(BaseModel):
    choice: AuthorityChoice
    candidates: list[Authority]


class DraftIn(BaseModel):
    topic: str = Field("", max_length=300)
    questions: list[str] = Field(default_factory=list, max_length=12)
    authority_id: str | None = None
    bpl: bool = False
    life_or_liberty: bool = False
    allow_llm_fix: bool = False


class DraftOut(BaseModel):
    draft: Draft
    validation: ValidationReport
    questions: list[str]
    notes: list[str]
    fee: dict
    trace_id: str


class DeadlinesIn(BaseModel):
    filed_on: date
    via_apio: bool = False
    life_or_liberty: bool = False
    title: str = Field("RTI application", max_length=120)


class DeadlinesOut(BaseModel):
    deadlines: Deadlines
    ics: str


class AppealIn(BaseModel):
    topic: str = Field("Request for records", max_length=300)
    authority_id: str | None = None
    filed_on: date
    via_apio: bool = False
    life_or_liberty: bool = False
    outcome_description: str = Field("", max_length=1500)
    explicit_outcome: OutcomeType | None = None
    rti_ref: str = Field("[Original RTI Registration / Postal Receipt No.]", max_length=120)
    pio_reply_date: str | None = None


class AppealOut(BaseModel):
    classification: AppealClassification
    appeal_draft: Draft
    deadlines: Deadlines


class ExportIn(BaseModel):
    text: str = Field(max_length=12000)


def _state(s: str) -> str:
    if s not in STATES:
        raise HTTPException(422, f"state must be one of {sorted(STATES)}")
    return s


@app.get("/health")
def health():
    return {"ok": True, "version": "1.0.0"}


@app.get("/api/status")
def status():
    return {
        "ai_available": orch.ai_ready(),
        "ai_configured": bool(orch.pool.providers),
        "daily_cases_left": orch.budget.left(),
        "providers": [p.name for p in orch.pool.providers],
        "supported_states": sorted(STATES),
    }


@app.get("/api/playbooks")
def playbooks():
    return [{"id": p["id"], "title": p["title"], "reviewed": p.get("reviewed", False)} for p in kb.playbooks().values()]


@app.get("/api/authorities")
def authorities(state: str = "tamil_nadu"):
    return [a.model_dump() for a in kb.allowed_authorities(_state(state))]


@app.get("/api/act")
def act():
    return kb.act()


@app.post("/api/analyze", response_model=AnalyzeResponse)
@limiter.limit(os.getenv("ANALYZE_LIMIT", "30/hour"))
async def analyze(request: Request, body: AnalyzeIn):
    return await orch.analyze(body.text, _state(body.state), body.playbook_id)


@app.post("/api/route", response_model=RouteOut)
@limiter.limit("120/hour")
async def route(request: Request, body: RouteIn):
    choice, cands = await route_node(
        body.facts,
        body.reframe,
        _state(body.state),
        orch.pool,
        playbook_id=body.playbook_id,
        allow_llm=orch.ai_ready(),
    )
    return RouteOut(choice=choice, candidates=cands)


@app.post("/api/draft", response_model=DraftOut)
@limiter.limit(os.getenv("DRAFT_LIMIT", "600/hour"))
async def draft(request: Request, body: DraftIn):
    letter, report, qs, notes, tid = await orch.draft(
        body.topic or "Request for records",
        body.questions,
        body.authority_id,
        body.bpl,
        body.life_or_liberty,
        body.allow_llm_fix,
    )
    return DraftOut(
        draft=letter,
        validation=report,
        questions=qs,
        notes=notes,
        fee=kb.fee_info(kb.authorities().get(body.authority_id or "")),
        trace_id=tid,
    )


@app.post("/api/deadlines", response_model=DeadlinesOut)
def deadlines(body: DeadlinesIn):
    d = compute(body.filed_on, body.via_apio, body.life_or_liberty)
    return DeadlinesOut(deadlines=d, ics=to_ics(d, body.title))


@app.post("/api/appeal", response_model=AppealOut)
@limiter.limit("60/hour")
def draft_appeal(request: Request, body: AppealIn):
    clean_desc = redact(body.outcome_description)
    cls = classify_outcome(clean_desc, explicit_outcome=body.explicit_outcome)
    d = compute(body.filed_on, body.via_apio, body.life_or_liberty)
    auth = kb.authorities().get(body.authority_id or "")
    appeal_doc = build_first_appeal(
        topic=body.topic or "Request for records",
        authority=auth,
        filed_on=body.filed_on,
        reply_due=d.reply_due,
        classification=cls,
        rti_ref=body.rti_ref,
        pio_reply_date=body.pio_reply_date,
        citizen_note=clean_desc,
    )
    return AppealOut(classification=cls, appeal_draft=appeal_doc, deadlines=d)


@app.post("/api/export/docx")
@limiter.limit("60/hour")
def export_docx(request: Request, body: ExportIn):
    return Response(
        letter_to_docx(body.text),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": 'attachment; filename="rti-document.docx"'},
    )


@app.get("/api/trace/{trace_id}")
def get_trace(trace_id: str):
    t = trace_store.get(trace_id)
    if not t:
        raise HTTPException(404, "trace not found")
    return t

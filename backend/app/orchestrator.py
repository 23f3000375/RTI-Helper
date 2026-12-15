"""Service ladder: playbook -> cache -> LLM pool -> guided mode. The user never sees an error page."""
import hashlib, os, time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from pydantic import BaseModel, Field
from . import kb
from .llm import Pool, PoolExhausted
from .nodes import analyze as A
from .nodes.validate import fix_requests, validate
from .nodes.draft import build_letter
from .nodes import validate as V
from .redact import redact, normalise
from .retrieval import match_playbook
from .schemas import AnalyzeOut, Draft, Facts, FixOut, Reframe, ValidationReport
from .trace import Trace


class AnalyzeResponse(BaseModel):
    facts: Facts
    reframe: Reframe
    mode: str                      # 'playbook' | 'llm' | 'guided'
    playbook_id: str | None = None
    degraded: bool = False         # AI was wanted but unavailable
    degraded_reason: str = ""
    clarifying: list[str] = Field(default_factory=list)
    llm_calls: int = 0
    trace_id: str = ""


class TTLCache:
    def __init__(self, ttl=86400, maxsize=500):
        self.ttl, self.maxsize, self.d = ttl, maxsize, OrderedDict()

    def get(self, k):
        v = self.d.get(k)
        if not v or time.time() - v[0] > self.ttl:
            self.d.pop(k, None)
            return None
        self.d.move_to_end(k)
        return v[1]

    def set(self, k, val):
        self.d[k] = (time.time(), val)
        self.d.move_to_end(k)
        while len(self.d) > self.maxsize:
            self.d.popitem(last=False)


class DailyBudget:
    """Global cap on cases that may use the LLM per day (IST). After it, only playbook/guided modes run."""
    def __init__(self, cap: int):
        self.cap, self.day, self.used = cap, None, 0

    def _roll(self):
        today = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()
        if today != self.day:
            self.day, self.used = today, 0

    def allow(self) -> bool:
        self._roll()
        return self.used < self.cap

    def spend(self):
        self._roll()
        self.used += 1

    def left(self) -> int:
        self._roll()
        return max(0, self.cap - self.used)


class Orchestrator:
    def __init__(self, pool: Pool | None = None):
        self.pool = pool or Pool.from_env()
        self.cache = TTLCache()
        self.budget = DailyBudget(int(os.getenv("DAILY_LLM_CASES", "300")))

    def ai_ready(self) -> bool:
        return self.pool.available("quality") and self.budget.allow()

    async def analyze(self, text: str, state_key: str, playbook_id: str | None = None) -> AnalyzeResponse:
        trace = Trace()
        clean = redact(text)
        pbs = kb.playbooks()

        # Guided path: user picked a category, no AI needed
        if playbook_id and playbook_id in pbs:
            pb = pbs[playbook_id]
            return self._done(trace, AnalyzeResponse(
                facts=Facts(problem_summary=clean[:300], state=state_key), reframe=A.reframe_from_playbook(pb),
                mode="playbook", playbook_id=pb["id"]))

        pb, hits = match_playbook(clean)
        if pb and hits >= 2:                                           # L0: strong playbook match, 0 LLM calls
            return self._done(trace, AnalyzeResponse(
                facts=Facts(problem_summary=clean[:300], state=state_key), reframe=A.reframe_from_playbook(pb),
                mode="playbook", playbook_id=pb["id"]))

        key = hashlib.sha256(f"{normalise(clean)}|{state_key}".encode()).hexdigest()   # L1: cache
        hit = self.cache.get(key)
        if hit:
            return hit.model_copy(update={"trace_id": trace.id, "llm_calls": 0})

        if not clean.strip():
            return self._done(trace, AnalyzeResponse(facts=Facts(state=state_key), reframe=Reframe(), mode="guided"))

        if self.ai_ready():                                            # L2: provider pool
            try:
                out = await self.pool.generate_json(
                    AnalyzeOut, A.SYSTEM, A.build_prompt(clean, state_key, pb if hits == 1 else None),
                    lane="quality", trace=trace, node="analyze", max_tokens=1100)
                out = A.clean(out, state_key)
                self.budget.spend()
                resp = AnalyzeResponse(facts=out.facts, reframe=out.reframe, mode="llm",
                                       playbook_id=pb["id"] if pb and hits == 1 else None,
                                       clarifying=out.facts.missing)
                if out.reframe.requests:
                    self.cache.set(key, resp)
                return self._done(trace, resp)
            except PoolExhausted:
                reason = "All AI providers are busy right now."
        else:
            reason = "The daily AI limit has been reached." if not self.budget.allow() else "AI is not configured."

        # L4: guided mode (no AI): user picks a category or writes questions by hand
        return self._done(trace, AnalyzeResponse(
            facts=Facts(problem_summary=clean[:300], state=state_key), reframe=Reframe(), mode="guided",
            degraded=True, degraded_reason=reason + " Pick the closest category below or write your own questions."))

    def _done(self, trace: Trace, resp: AnalyzeResponse) -> AnalyzeResponse:
        trace.finish()
        resp.trace_id, resp.llm_calls = trace.id, trace.llm_calls
        return resp

    async def draft(self, topic, questions, authority_id, bpl=False, life_or_liberty=False, allow_llm_fix=False):
        trace = Trace()
        authority = kb.authorities().get(authority_id or "")
        info = kb.fee_info(authority)
        limit = info.get("word_limit")
        qs, notes = fix_requests(questions)
        letter = build_letter(topic, qs, authority, bpl, life_or_liberty)
        report = V.validate(letter.body_text, qs, limit)
        if not report.all_passed and allow_llm_fix and qs and self.ai_ready():     # at most 1 LLM retry
            failed = "; ".join(f"{c.rule}: {c.detail}" for c in report.checks if not c.passed and c.severity == "hard")
            user = ("Rewrite these RTI questions so they fix the problems listed. Keep meaning, ask for records, "
                    "no why-questions, stay concise.\nProblems: " + failed + "\nQuestions:\n"
                    + "\n".join(f"{i}. {q}" for i, q in enumerate(qs, 1)))
            try:
                out = await self.pool.generate_json(FixOut, "You edit RTI questions.", user, lane="quality",
                                                    trace=trace, node="fix_questions", max_tokens=700)
                self.budget.spend()
                qs, more = fix_requests(out.questions)
                notes += more + ["Rewrote questions with AI to fix failed checks"]
                letter = build_letter(topic, qs, authority, bpl, life_or_liberty)
                report = V.validate(letter.body_text, qs, limit)
            except PoolExhausted:
                notes.append("AI was unavailable for a rewrite; fix the flagged items by hand")
        trace.finish()
        return letter, report, qs, notes, trace.id

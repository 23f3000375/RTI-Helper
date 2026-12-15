from ..schemas import Authority, AuthorityChoice, Facts, Reframe, RerankOut
from .. import kb
from ..retrieval import rank_authorities, margin
from ..llm import Pool, PoolExhausted

SYSTEM = """You pick the public authority that holds the records an RTI request asks for.
Choose exactly one id from the candidates listed, or UNSURE if none clearly holds them. Never invent an id."""


async def route(facts: Facts, reframe: Reframe, state_key: str, pool: Pool, trace=None,
                playbook_id: str | None = None, allow_llm: bool = True):
    allowed = kb.allowed_authorities(state_key)
    pb = kb.playbooks().get(playbook_id or "")
    if pb:
        subset = [a for a in allowed if a.id in pb["authority_ids"]]
        allowed = subset or allowed
    query = " ".join([facts.department_hint or "", reframe.topic, facts.problem_summary,
                      " ".join(r.records_sought for r in reframe.requests)])
    ranked = rank_authorities(query, allowed, k=5)
    cands = [a.id for a, _ in ranked]
    if not ranked or ranked[0][1] <= 0:
        return AuthorityChoice(authority_id="UNSURE", candidates=[a.id for a in allowed[:5]], why="No clear match", method="none"), allowed[:5]
    m = margin(ranked)
    top = ranked[0][0]
    if m >= 0.3 or len(ranked) == 1:
        return AuthorityChoice(authority_id=top.id, confidence=round(min(0.95, 0.55 + m / 2), 2),
                               why="Best keyword match for the records you are asking for",
                               candidates=cands, method="retrieval"), [a for a, _ in ranked]
    if allow_llm and pool.available("cheap"):
        listing = "\n".join(f"id={a.id} | {a.name} | {a.category}" for a, _ in ranked)
        user = f"Records sought: {reframe.topic}\nProblem: {facts.problem_summary}\nCandidates:\n{listing}"
        try:
            out = await pool.generate_json(RerankOut, SYSTEM, user, lane="cheap", trace=trace, node="route_rerank", max_tokens=250)
            if out.authority_id in cands and out.confidence >= 0.6:
                return AuthorityChoice(authority_id=out.authority_id, confidence=out.confidence, why=out.why,
                                       candidates=cands, method="llm"), [a for a, _ in ranked]
        except PoolExhausted:
            pass
    return AuthorityChoice(authority_id="UNSURE", confidence=round(ranked[0][1] and 0.4, 2),
                           why="Several authorities could hold these records. Pick one, or check the department's website.",
                           candidates=cands, method="none"), [a for a, _ in ranked]

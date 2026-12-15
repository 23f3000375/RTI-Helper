import pytest
from app import kb
from app.llm import Pool, Provider, RateLimited, PoolExhausted, MockProvider
from app.nodes.route import route
from app.schemas import Facts, Reframe, InfoRequest, RerankOut


def rf(topic, summary):
    return Facts(problem_summary=summary), Reframe(topic=topic, requests=[InfoRequest(question="x", records_sought=topic)])


async def test_route_playbook_road_tn():
    f, r = rf("Repair of road", "pothole on my road")
    choice, _ = await route(f, r, "tamil_nadu", Pool([]), playbook_id="road-repair")
    assert choice.authority_id == "tn-gcc"


async def test_route_central_epfo():
    f, r = rf("PF claim status", "my provident fund claim is pending")
    choice, _ = await route(f, r, "other", Pool([]))
    assert choice.authority_id == "central-epfo"


async def test_other_state_never_gets_tn_local_body():
    f, r = rf("Road repair", "pothole on my road")
    choice, cands = await route(f, r, "other", Pool([]))
    assert all(a.level == "central" for a in cands)


class Flaky(Provider):
    def __init__(self, name, fail):
        super().__init__(name, "x://", "k", "m", "m")
        self.fail, self.calls = fail, 0

    async def generate_json(self, schema, system, user, lane, max_tokens=900, timeout=20.0):
        self.calls += 1
        if self.fail:
            raise RateLimited(120)
        return RerankOut(authority_id="a", confidence=0.9, why="ok")


async def test_pool_failover_and_cooldown():
    bad, good = Flaky("bad", True), Flaky("good", False)
    pool = Pool([bad, good])
    out = await pool.generate_json(RerankOut, "s", "u")
    assert out.authority_id == "a" and good.calls == 1
    await pool.generate_json(RerankOut, "s", "u")
    assert bad.calls <= 1                      # cooled down after first 429, not retried


async def test_pool_exhausted():
    pool = Pool([Flaky("a", True)])
    with pytest.raises(PoolExhausted):
        await pool.generate_json(RerankOut, "s", "u")
    assert not pool.available()

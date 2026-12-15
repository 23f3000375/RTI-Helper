from fastapi.testclient import TestClient
import app.main as m
from app.llm import Pool, MockProvider
from app.orchestrator import Orchestrator


def client(pool):
    m.orch = Orchestrator(pool)
    return TestClient(m.app)


def test_playbook_mode_needs_no_ai():
    c = client(Pool([]))
    r = c.post("/api/analyze", json={"text": "There is a big pothole on my road", "state": "tamil_nadu"}).json()
    assert r["mode"] == "playbook" and r["llm_calls"] == 0 and len(r["reframe"]["requests"]) >= 3


def test_guided_degrades_not_errors():
    c = client(Pool([]))
    r = c.post("/api/analyze", json={"text": "my neighbour's dog is noisy", "state": "tamil_nadu"})
    assert r.status_code == 200 and r.json()["mode"] == "guided" and r.json()["degraded"]


def test_status_reports_optional_ai_configuration():
    r = client(Pool([])).get("/api/status")
    assert r.status_code == 200
    assert r.json()["ai_available"] is False
    assert r.json()["ai_configured"] is False
    assert r.json()["providers"] == []


def test_full_flow_without_ai_and_docx():
    c = client(Pool([]))
    a = c.post("/api/analyze", json={"text": "pothole on my road", "state": "tamil_nadu"}).json()
    rt = c.post("/api/route", json={"facts": a["facts"], "reframe": a["reframe"], "state": "tamil_nadu", "playbook_id": a["playbook_id"]}).json()
    assert rt["choice"]["authority_id"] == "tn-gcc"
    qs = [q["question"] for q in a["reframe"]["requests"]]
    d = c.post("/api/draft", json={"topic": a["reframe"]["topic"], "questions": qs, "authority_id": "tn-gcc"}).json()
    assert d["validation"]["all_passed"] and "Greater Chennai Corporation" in d["draft"]["body_text"]
    dl = c.post("/api/deadlines", json={"filed_on": "2026-10-11", "title": "Road"}).json()
    assert dl["deadlines"]["reply_due"] == "2026-11-10" and "BEGIN:VCALENDAR" in dl["ics"]
    x = c.post("/api/export/docx", json={"text": d["draft"]["body_text"]})
    assert x.status_code == 200 and x.content[:2] == b"PK"


def test_llm_path_and_cache_with_mock():
    c = client(Pool([MockProvider()]))
    body = {"text": "my landlord keeps my deposit and the housing board ignores me", "state": "other"}
    r1 = c.post("/api/analyze", json=body).json()
    assert r1["mode"] == "llm" and r1["llm_calls"] == 1
    r2 = c.post("/api/analyze", json=body).json()
    assert r2["llm_calls"] == 0 and r2["reframe"]["topic"] == r1["reframe"]["topic"]


def test_daily_cap_drops_to_guided():
    c = client(Pool([MockProvider()]))
    m.orch.budget.cap = 0
    r = c.post("/api/analyze", json={"text": "some unusual matter about a lost file", "state": "other"}).json()
    assert r["mode"] == "guided" and "limit" in r["degraded_reason"]


def test_input_cap_and_bad_state():
    c = client(Pool([]))
    assert c.post("/api/analyze", json={"text": "x" * 2001}).status_code == 422
    assert c.post("/api/analyze", json={"text": "a", "state": "mars"}).status_code == 422

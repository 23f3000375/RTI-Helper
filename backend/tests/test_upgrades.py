"""Tests for P1/P2 upgrades: verified KB, hybrid Hindi/Tamil/colloquial retrieval, single-subject & Sec 8(1)(j) validator, and Section 19(1) First Appeal."""
from datetime import date
from fastapi.testclient import TestClient

import app.main as m
from app import kb
from app.llm import Pool
from app.nodes.appeal import build_first_appeal, classify_outcome
from app.nodes.draft import build_letter
from app.nodes.validate import fix_requests, validate
from app.orchestrator import Orchestrator
from app.retrieval import match_playbook, rank_authorities


def _client():
    m.orch = Orchestrator(Pool([]))
    return TestClient(m.app)


def test_all_authorities_and_playbooks_verified():
    auths = list(kb.authorities().values())
    assert len(auths) >= 24
    assert all(a.verified and a.address and a.portal_url for a in auths)
    pbs = list(kb.playbooks().values())
    assert all(p.get("reviewed") is True for p in pbs)
    states = kb.states()
    for sk in ("central", "tamil_nadu", "karnataka", "maharashtra", "delhi"):
        assert states[sk]["verified"] is True and states[sk]["fee_inr"] == 10


def test_hybrid_colloquial_and_hindi_tamil_retrieval():
    # Colloquial query with zero literal 'epfo' acronym
    cands = kb.allowed_authorities("other")
    ranked = rank_authorities("Employer deducted salary retirement money on payslip and UAN passbook is empty", cands)
    assert ranked[0][0].id == "central-epfo"

    # Hindi & Tamil playbook matching with 0 LLM calls
    pb_hi, hits_hi = match_playbook("मेरा आयकर रिफंड 4 महीने से अटका हुआ है")
    assert pb_hi is not None and pb_hi["id"] == "income-tax-refund" and hits_hi >= 2

    pb_ta, hits_ta = match_playbook("எங்கள் பகுதியில் குடிநீர் மற்றும் சாக்கடை பிரச்சனை")
    assert pb_ta is not None and pb_ta["id"] == "water-sewage" and hits_ta >= 2


def test_single_subject_and_section_8_privacy_validator():
    mixed_qs = [
        "Please provide the complaint register for potholes on Anna Nagar road since Jan 2026.",
        "Please provide the processing log of my income tax ITR refund for AY 2026-27.",
        "Please provide the home address of the clerk handling the file.",
    ]
    letter = build_letter("Mixed request", mixed_qs, kb.authorities()["tn-gcc"])
    rep = validate(letter.body_text, mixed_qs, 500)
    by_rule = {c.rule: c for c in rep.checks}
    assert not by_rule["Section 8(1)(j) privacy"].passed
    assert not by_rule["Single subject"].passed

    fixed_qs, _ = fix_requests(mixed_qs)
    fixed_letter = build_letter("Mixed request", fixed_qs, kb.authorities()["tn-gcc"])
    rep2 = validate(fixed_letter.body_text, fixed_qs, 500)
    by_rule2 = {c.rule: c for c in rep2.checks}
    assert by_rule2["Section 8(1)(j) privacy"].passed
    assert rep2.all_passed


def test_outcome_classifier_and_first_appeal_endpoint():
    assert classify_outcome("35 days passed and PIO gave no response at all").outcome == "no_reply"
    assert classify_outcome("Rejected citing Section 8(1)(j) confidential exemption").outcome == "section_8_rejection"
    assert classify_outcome("PIO asked thousands of rupees as search fee after 30 days").outcome == "unreasonable_fee"
    assert classify_outcome("Returned saying not our department, apply elsewhere").outcome == "wrongful_transfer_refusal"
    assert classify_outcome("Gave a vague reply and skipped question 2 and 3").outcome == "incomplete_or_evasive"

    c = _client()
    res = c.post(
        "/api/appeal",
        json={
            "topic": "Status of PF claim",
            "authority_id": "central-epfo",
            "filed_on": "2026-10-01",
            "outcome_description": "40 days passed and no reply received from CPIO",
            "rti_ref": "EPFOG/R/2026/11223",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["classification"]["outcome"] == "no_reply"
    assert "Section 19(1)" in body["appeal_draft"]["body_text"]
    assert "Section 7(6)" in body["appeal_draft"]["body_text"]
    assert "EPFO Head Office" in body["appeal_draft"]["body_text"]


def test_expanded_states_accepted_by_api():
    c = _client()
    for st in ("tamil_nadu", "karnataka", "maharashtra", "delhi", "other"):
        r = c.get(f"/api/authorities?state={st}")
        assert r.status_code == 200 and len(r.json()) >= 10

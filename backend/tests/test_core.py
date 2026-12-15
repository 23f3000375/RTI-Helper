from datetime import date
import pytest
from app.redact import redact
from app.deadlines import compute, to_ics
from app.nodes.validate import validate, fix_requests, APPLICANT_PLACEHOLDERS
from app.nodes.draft import build_letter
from app import kb
from app.retrieval import match_playbook


def test_redact():
    t = redact("call 9876543210 or mail a.b@x.in, aadhaar 1234 5678 9012, PAN ABCDE1234F")
    assert "9876543210" not in t and "a.b@x.in" not in t and "1234 5678 9012" not in t and "ABCDE1234F" not in t


def test_deadlines_month_end_and_apio():
    d = compute(date(2026, 1, 31))
    assert d.reply_due == date(2026, 3, 2) and d.first_appeal_by == date(2026, 4, 1)
    assert compute(date(2026, 1, 31), via_apio=True).reply_due == date(2026, 3, 7)
    assert compute(date(2026, 10, 10), life_or_liberty=True).reply_due == date(2026, 10, 12)


def test_ics_shape():
    ics = to_ics(compute(date(2026, 10, 11)), "Road repair")
    assert ics.startswith("BEGIN:VCALENDAR") and ics.count("BEGIN:VEVENT") == 2 and "\r\n" in ics
    assert "DTSTART;VALUE=DATE:20261110" in ics


GOOD_QS = [
    "Please provide a certified copy of the complaint register entries for the road since 1 Jan 2026.",
    "Please provide the work order and sanctioned amount for repairs in the last 3 years.",
    "Please provide the name and designation of the officer responsible.",
]


def _letter(qs, bpl=False):
    return build_letter("Road repair", qs, kb.authorities()["tn-gcc"], bpl)


def test_good_letter_passes():
    l = _letter(GOOD_QS)
    r = validate(l.body_text, GOOD_QS, 500)
    assert r.all_passed, [c for c in r.checks if not c.passed]
    for p in APPLICANT_PLACEHOLDERS:
        assert p in l.body_text


def test_why_question_fixed_and_flagged():
    qs = ["Why has the road not been repaired?", *GOOD_QS[:2]]
    assert not validate(_letter(qs).body_text, qs, 500).all_passed
    fixed, notes = fix_requests(qs)
    assert not fixed[0].lower().startswith("why") and notes
    assert validate(_letter(fixed).body_text, fixed, 500).all_passed


def test_length_and_reason_rules():
    long_qs = [GOOD_QS[0] + " " + "word " * 200] * 3
    assert not validate(_letter(long_qs).body_text, long_qs, 500).all_passed
    body = _letter(GOOD_QS).body_text + "\nThe reason for seeking this information is that I am angry."
    assert not validate(body, GOOD_QS, 500).all_passed


def test_dedupe_and_cap():
    fixed, _ = fix_requests(["Copy of order."] * 3 + [f"Copy of record {i}." for i in range(10)])
    assert len(fixed) == 7 and len(set(fixed)) == 7


def test_bpl_fee_line():
    assert "Section 7(5)" in _letter(GOOD_QS, bpl=True).body_text


def test_playbook_match():
    pb, hits = match_playbook("There is a huge pothole on my road in Adyar")
    assert pb["id"] == "road-repair" and hits >= 2
    assert match_playbook("hello there")[1] == 0

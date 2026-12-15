"""
P1 Spec Feature: Post-Filing CPIO Outcome Classifier & Section 19(1) First Appeal Drafter.
Classifies citizen post-filing status into statutory appellate grounds and builds a code-owned
Section 19(1) First Appeal letter (0 LLM calls required; optional LLM ground refinement supported).
"""
from __future__ import annotations

from datetime import date
import re
from typing import Literal

from pydantic import BaseModel, Field
from ..schemas import Authority, Draft
from .. import kb
from .validate import words

OutcomeType = Literal[
    "no_reply",
    "incomplete_or_evasive",
    "section_8_rejection",
    "unreasonable_fee",
    "wrongful_transfer_refusal",
]


class AppealClassification(BaseModel):
    outcome: OutcomeType
    confidence: float
    statutory_sections: list[str]
    ground_heading: str
    legal_argument: str
    prayer: str


_OUTCOME_RULES: list[tuple[OutcomeType, list[str], list[str], str, str, str]] = [
    (
        "no_reply",
        ["no reply", "no response", "not replied", "30 days passed", "no decision", "silent", "ignored", "deemed refusal", "कोई जवाब नहीं", "பதில் இல்லை"],
        ["7(1)", "7(2)", "7(6)", "19(1)"],
        "Deemed refusal under Section 7(2) — expiry of statutory 30-day period under Section 7(1)",
        "More than 30 days (35 days if submitted via APIO) have elapsed since the application was filed, and no decision or information has been received from the PIO. Under Section 7(2) of the Right to Information Act, 2005, failure to give a decision within the period specified under Section 7(1) is deemed to be a refusal of the request.",
        "Direct the PIO to supply the complete requested information immediately and free of charge, as mandated by Section 7(6) of the Act where time limits are breached.",
    ),
    (
        "section_8_rejection",
        ["section 8", "8(1)", "exempt", "confidential", "third party", "privacy", "fiduciary", "refused citing", "denied citing", "sec 8"],
        ["8(1)", "8(2)", "10", "19(1)", "19(5)"],
        "Unjustified invocation of Section 8(1) exemption without speaking order or severability under Section 10",
        "The PIO refused disclosure by citing an exemption clause without demonstrating how disclosure would harm a protected interest. Under Section 19(5) of the RTI Act, 2005, the onus to prove that a denial of a request was justified lies strictly on the PIO. Further, under Section 10(1), any non-exempt portion of the record must be severed and disclosed.",
        "Set aside the PIO's refusal order, apply severability under Section 10(1) if any specific personal identifier requires redaction, and direct disclosure of the official administrative records sought.",
    ),
    (
        "unreasonable_fee",
        ["huge fee", "excessive fee", "excessive photocopy", "extra money", "thousands of rupees", "search fee", "manpower cost", "photocopy fee", "photocopy charge"],
        ["7(3)", "7(5)", "7(6)", "19(1)"],
        "Demand of fee beyond prescribed Copying Rules / after expiry of Section 7(1) timeline",
        "The PIO has demanded charges that either exceed the statutory copying rate prescribed under the applicable RTI Fee and Cost Rules (Rs. 2 per A4/A3 page) or were demanded after the 30-day limit had already expired. Under Section 7(3), any further fee calculation must be itemized, and under Section 7(6), no additional fee can be charged once the statutory 30-day window has lapsed.",
        "Quash the irregular fee demand and direct the PIO to furnish the requested copies strictly in accordance with Section 7(5) and Section 7(6) of the Act.",
    ),
    (
        "wrongful_transfer_refusal",
        ["not our department", "apply elsewhere", "file separately", "does not pertain", "returned application", "refused to transfer", "section 6(3)"],
        ["6(3)", "19(1)"],
        "Failure to transfer application within 5 days under Section 6(3)",
        "Instead of transferring the application (or the relevant points) to the public authority holding the records within 5 days as mandatorily required by Section 6(3) of the RTI Act, 2005, the PIO returned or rejected the request asking the applicant to apply elsewhere.",
        "Direct the PIO to supply all records held by this authority and immediately transfer any remaining portion under Section 6(3) under intimation to the appellant.",
    ),
    (
        "incomplete_or_evasive",
        ["incomplete", "partial", "evasive", "vague reply", "skipped question", "irrelevant", "website link", "illegible", "missing pages", "not answered point"],
        ["2(f)", "7(1)", "19(1)"],
        "Incomplete, vague, or point-skipping reply furnished by the PIO",
        "The reply received from the PIO does not provide point-by-point certified records for all items requested in the original Section 6(1) application, leaving specific record queries unanswered or answered evasively without citing any statutory exemption under Section 8 or Section 9.",
        "Direct the PIO to furnish complete, point-by-point certified copies of the omitted records free of further cost within a fixed time frame, and grant an opportunity of hearing if required.",
    ),
]


def classify_outcome(description: str, explicit_outcome: OutcomeType | None = None) -> AppealClassification:
    """Deterministic post-filing outcome classifier mapping citizen status descriptions to Section 19(1) grounds."""
    if explicit_outcome:
        for code, _, secs, head, arg, pray in _OUTCOME_RULES:
            if code == explicit_outcome:
                return AppealClassification(
                    outcome=code,
                    confidence=0.98,
                    statutory_sections=secs,
                    ground_heading=head,
                    legal_argument=arg,
                    prayer=pray,
                )

    low = description.lower().strip()
    best_match = None
    best_hits = 0
    for row in _OUTCOME_RULES:
        hits = sum(1 for kw in row[1] if kw in low)
        if hits > best_hits:
            best_hits = hits
            best_match = row

    chosen = best_match or (_OUTCOME_RULES[0] if not low else _OUTCOME_RULES[4])
    conf = round(min(0.95, 0.62 + 0.14 * best_hits), 2) if best_hits > 0 else 0.58
    return AppealClassification(
        outcome=chosen[0],
        confidence=conf,
        statutory_sections=chosen[2],
        ground_heading=chosen[3],
        legal_argument=chosen[4],
        prayer=chosen[5],
    )


def build_first_appeal(
    topic: str,
    authority: Authority | None,
    filed_on: date,
    reply_due: date,
    classification: AppealClassification,
    rti_ref: str = "[Original RTI Registration / Postal Receipt No.]",
    pio_reply_date: str | None = None,
    citizen_note: str = "",
) -> Draft:
    """Code-owned Section 19(1) First Appeal letter template."""
    auth_name = authority.name if authority else "[Name of the Public Authority]"
    faa_desig = authority.faa_designation if authority else "First Appellate Authority"
    addr = authority.address if (authority and authority.address) else "[Address of the First Appellate Authority]"
    info = kb.fee_info(authority)
    fa_fee = info.get("first_appeal_fee_inr", 0)
    fee_line = (
        f"First Appeal Fee: Rs {fa_fee} paid as prescribed under applicable State RTI Rules by [Appeal fee payment details]."
        if fa_fee and fa_fee > 0
        else "First Appeal Fee: No fee is prescribed for filing a First Appeal under Section 19(1) for this public authority."
    )

    reply_fact = (
        f"2. The PIO issued a reply dated {pio_reply_date} (copy enclosed), whereas the statutory reply due date was {reply_due.isoformat()}."
        if pio_reply_date
        else f"2. The statutory 30-day period under Section 7(1) expired on {reply_due.isoformat()}, and no decision/complete reply has been received till date."
    )
    extra_fact = f"\n3. Specific Deficiency / Context: {citizen_note.strip()}" if citizen_note.strip() else ""

    subject = f"First Appeal under Section 19(1) of the Right to Information Act, 2005 regarding: {topic}".strip()
    body = f"""To,
The {faa_desig},
{auth_name},
{addr}

Date: [Date]
Place: [Place]

Subject: {subject}
Reference: Original RTI Application dated {filed_on.isoformat()} ({rti_ref})

Sir/Madam,

Being aggrieved by the response / non-response of the Public Information Officer to my RTI application cited above, I hereby prefer this First Appeal under Section 19(1) of the Right to Information Act, 2005:

1. I submitted an RTI application under Section 6(1) on {filed_on.isoformat()} seeking recorded information regarding "{topic}" (copy of original application and fee receipt enclosed).
{reply_fact}{extra_fact}

Ground of Appeal ({classification.ground_heading}):
{classification.legal_argument}

Prayer / Relief Sought:
{classification.prayer} I also request an opportunity to be heard (in person or via video/telephone) before this appeal is disposed of within the statutory period under Section 19(6).

{fee_line}

Enclosures:
1. Copy of original Section 6(1) RTI application dated {filed_on.isoformat()} and proof of dispatch/fee
2. Copy of PIO reply (if received)

Yours faithfully,
[Applicant name]
[Applicant address]
[Mobile / email]
"""
    return Draft(
        subject=subject,
        body_text=body,
        word_count=words(body),
        placeholders=sorted(set(re.findall(r"\[[^\]]+\]", body))),
    )

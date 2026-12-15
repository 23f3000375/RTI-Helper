"""Deterministic rule validator + single-subject & Section 8(1)(j) critic + deterministic fixes."""
import re
from ..schemas import Check, ValidationReport

APPLICANT_PLACEHOLDERS = ["[Applicant name]", "[Applicant address]", "[Mobile / email]", "[Place]", "[Date]"]
_WHY = re.compile(r"^\s*(why|for what reason|what is the reason|how come|whether you (will|would))\b", re.I)
_REASON_PARA = re.compile(r"(reason for (seeking|requesting)|because i need|purpose of (this )?(request|application))", re.I)
_RECORDISH = re.compile(r"\b(file|order|register|report|copy|copies|certified|record|records|notings?|certificate|statement|log|circular|rule|"
                        r"between|since|from|dated|during|last \d+ years?|name and designation|status)\b", re.I)
_ACCUSE = re.compile(r"\b(corrupt|corruption|bribe|thief|idiot|incompetent|useless|cheat|cheating|harass(ed|ment)?|liar)\b", re.I)
_SLOT = re.compile(r"\[[^\]]+\]")
_THIRD_PARTY_PII = re.compile(
    r"\b(home address of|personal mobile number of|aadhaar number of|pan number of|bank statement of|salary slip of|"
    r"medical record of|caste certificate of|call detail record)\b",
    re.I,
)

# Disjoint subject clusters to detect multi-department single-application mixing
_SUBJECT_CLUSTERS = {
    "civic_roads_water": re.compile(r"\b(potholes?|road repair|stormwater|sewage|garbage|streetlights?|cmwssb)\b", re.I),
    "income_tax": re.compile(r"\b(income tax|itr|26as|tds|cbdt)\b", re.I),
    "passport_immigration": re.compile(r"\b(passport|tatkal|police verification for passport)\b", re.I),
    "provident_fund": re.compile(r"\b(epfo|provident fund|uan|form 19)\b", re.I),
    "electricity_utility": re.compile(r"\b(tneb|tangedco|tnpdcl|electricity meter|transformer)\b", re.I),
    "board_university": re.compile(r"\b(cbse|marksheet|revaluation|degree certificate)\b", re.I),
}


def words(text: str) -> int:
    return len(text.split())


def detect_subject_clusters(questions: list[str]) -> list[str]:
    joined = " ".join(questions)
    return sorted([name for name, rx in _SUBJECT_CLUSTERS.items() if rx.search(joined)])


def fix_requests(questions: list[str]) -> tuple[list[str], list[str]]:
    """Cheap, safe deterministic repairs applied before any LLM retry."""
    notes, out, seen = [], [], set()
    for q in questions:
        q = re.sub(r"^\s*\d+[.)]\s*", "", q).strip()
        if not q:
            continue
        if _WHY.match(q):
            q = ("Please provide a certified copy of the file notings and orders that record the reasons, if any, "
                 "on the matter raised in this question: \"" + q.strip(" ?.") + "\".")
            notes.append("Rewrote a why-question into a request for records")
        if _THIRD_PARTY_PII.search(q):
            q = ("Please provide the official name, designation and office contact details (excluding exempt personal "
                 "particulars under Section 8(1)(j)) recorded in the file regarding this matter.")
            notes.append("Redacted third-party personal data request to comply with Section 8(1)(j)")
        key = q.lower()
        if key in seen:
            notes.append("Removed a duplicate question")
            continue
        seen.add(key)
        out.append(q)
    if len(out) > 7:
        notes.append(f"Kept the first 7 of {len(out)} questions")
        out = out[:7]
    return out, notes


def validate(body_text: str, questions: list[str], word_limit: int | None) -> ValidationReport:
    limit = word_limit or 500
    wc = words(body_text)
    checks: list[Check] = []
    add = lambda rule, ok, detail="", sev="hard": checks.append(Check(rule=rule, passed=ok, detail=detail, severity=sev))

    add("Length", wc <= limit, f"{wc} words (limit {limit})")
    add("Question count", 3 <= len(questions) <= 7, f"{len(questions)} questions (need 3 to 7)")
    bad_why = [i + 1 for i, q in enumerate(questions) if _WHY.match(q)]
    add("No why-questions", not bad_why, f"Questions {bad_why} ask why; ask for records instead" if bad_why else "")
    add("No reason given", not _REASON_PARA.search(body_text), "Section 6(2): you need not give a reason")
    add("Statute cited", "Section 6(1)" in body_text and "Section 7(1)" in body_text, "Cites Sections 6(1) and 7(1)")
    add("Fee line", bool(re.search(r"\bfee\b", body_text, re.I)), "States how the fee is paid or exempt")
    missing = [p for p in APPLICANT_PLACEHOLDERS if p not in body_text]
    add("Applicant fields", not missing, f"Missing {missing}" if missing else "")
    bad_pii = [i + 1 for i, q in enumerate(questions) if _THIRD_PARTY_PII.search(q)]
    add(
        "Section 8(1)(j) privacy",
        not bad_pii,
        f"Questions {bad_pii} request third-party private details exempt under Section 8(1)(j)" if bad_pii else "",
        "hard",
    )

    vague = [i + 1 for i, q in enumerate(questions) if not _RECORDISH.search(q)]
    add("Specific and record-based", not vague, f"Questions {vague} do not name a record or period" if vague else "", "soft")
    add("Neutral tone", not _ACCUSE.search(body_text), "Remove accusatory words; RTI asks for records, not blame", "soft")
    clusters = detect_subject_clusters(questions)
    add(
        "Single subject",
        len(clusters) <= 1,
        f"Mixes unrelated subjects ({', '.join(clusters)}); file separate RTIs per department to avoid Section 6(3) delays"
        if len(clusters) > 1
        else "",
        "soft",
    )
    slots = sorted({s for q in questions for s in _SLOT.findall(q)})
    add("Details filled in", not slots, f"Still to fill in: {', '.join(slots)}" if slots else "", "soft")

    hard_ok = all(c.passed for c in checks if c.severity == "hard")
    return ValidationReport(
        checks=checks,
        all_passed=hard_ok,
        warnings=sum(1 for c in checks if c.severity == "soft" and not c.passed),
    )

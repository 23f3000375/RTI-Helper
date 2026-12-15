"""Code-owned letter template. The model never writes the legal scaffolding."""
import re
from ..schemas import Authority, Draft
from .. import kb
from .validate import words


def fee_line(authority: Authority | None, bpl: bool) -> str:
    if bpl:
        return ("I belong to a family below the poverty line. A copy of my BPL card is enclosed, "
                "and the application fee is exempt under Section 7(5) of the Act.")
    info = kb.fee_info(authority)
    if info.get("fee_inr"):
        return f"I am paying the application fee of Rs {info['fee_inr']} by [Payment details: mode and reference number]."
    return "I am paying the application fee prescribed under the applicable rules by [Payment details: mode, amount and reference number]."


def build_letter(topic: str, questions: list[str], authority: Authority | None,
                 bpl: bool = False, life_or_liberty: bool = False) -> Draft:
    name = authority.name if authority else "[Name of the public authority]"
    desig = authority.pio_designation if authority else "Public Information Officer"
    addr = (authority.address if authority and authority.address else "[Address of the PIO: see the department's website]")
    subject = f"Request for information under Section 6(1) of the Right to Information Act, 2005: {topic}".strip()
    qs = "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1))
    urgency = ("\nThis information concerns the life or liberty of a person, so I request it within 48 hours, "
               "as provided in the proviso to Section 7(1).\n") if life_or_liberty else ""
    body = f"""To,
The {desig},
{name},
{addr}

Date: [Date]
Place: [Place]

Subject: {subject}

Sir/Madam,

Under Section 6(1) of the Right to Information Act, 2005, I request the following information, as certified copies where records exist:

{qs}

{fee_line(authority, bpl)}
{urgency}
I request that the information be provided within 30 days, as required by Section 7(1) of the Act. If any part of this application relates to another public authority, please transfer it under Section 6(3) and inform me.

Yours faithfully,
[Applicant name]
[Applicant address]
[Mobile / email]
"""
    return Draft(subject=subject, body_text=body, word_count=words(body),
                 placeholders=sorted(set(re.findall(r"\[[^\]]+\]", body))))

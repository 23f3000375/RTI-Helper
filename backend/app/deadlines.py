import hashlib
from datetime import date, datetime, timedelta, timezone
from .schemas import Deadlines


def compute(filed_on: date, via_apio: bool = False, life_or_liberty: bool = False) -> Deadlines:
    if life_or_liberty:
        due = filed_on + timedelta(days=2)
        note = "Life or liberty: reply due within 48 hours (Section 7(1) proviso)."
    else:
        due = filed_on + timedelta(days=35 if via_apio else 30)
        note = "Filed through an APIO: 5 extra days (Section 5(2))." if via_apio else "30 days from receipt (Section 7(1))."
    return Deadlines(filed_on=filed_on, reply_due=due, first_appeal_by=due + timedelta(days=30), note=note)


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _event(uid_seed: str, day: date, summary: str, desc: str, stamp: str) -> list[str]:
    uid = hashlib.sha1(uid_seed.encode()).hexdigest()[:16] + "@rti-agent"
    return [
        "BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{stamp}",
        f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
        f"SUMMARY:{_esc(summary)}", f"DESCRIPTION:{_esc(desc)}",
        "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(summary)}", "TRIGGER:-P7D", "END:VALARM",
        "END:VEVENT",
    ]


def to_ics(d: Deadlines, title: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//rti-agent//EN", "CALSCALE:GREGORIAN"]
    lines += _event(f"due{d.filed_on}{title}", d.reply_due, f"RTI reply due: {title}",
                    "If there is no reply by today, it counts as a deemed refusal (Section 7(2)). You may file a first appeal.", stamp)
    lines += _event(f"app{d.filed_on}{title}", d.first_appeal_by, f"RTI first appeal deadline: {title}",
                    "Last day to file the first appeal under Section 19(1), counted from the reply due date.", stamp)
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"

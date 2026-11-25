"""마감일을 종일 일정 하나짜리 iCalendar(.ics) 텍스트로 만든다(RFC 5545)."""

import hashlib
from datetime import date, datetime, timedelta, timezone


def _escape(text: str) -> str:
    text = text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return text.replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n")


def _fold(line: str) -> str:
    """75바이트 넘는 줄을 접는다(UTF-8 글자를 자르지 않는다)."""
    out, current = [], b""
    for ch in line:
        encoded = ch.encode("utf-8")
        if len(current) + len(encoded) > 75:
            out.append(current.decode("utf-8"))
            current = b" "
        current += encoded
    out.append(current.decode("utf-8"))
    return "\r\n".join(out)


def make_ics(item: dict, now: datetime | None = None) -> str:
    """item(id, subject, deadline, summary)으로 .ics 텍스트를 만든다. deadline 없으면 ValueError."""
    if not item.get("deadline"):
        raise ValueError("마감일이 없는 메일이다")
    day = date.fromisoformat(item["deadline"])
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    uid = hashlib.sha256(item["id"].encode("utf-8")).hexdigest()[:24] + "@mailbrief"
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//mailbrief//agent//KO",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{stamp}",
        f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
        f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
        f"SUMMARY:{_escape('[마감] ' + item.get('subject', ''))}",
        f"DESCRIPTION:{_escape(item.get('summary') or '')}",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"

"""Deadlines: turn written dates into real dates (in code), find conflicts, export a calendar.

Dates are parsed by code ("Friday the fourth of December, by noon" -> 2026-12-04 12:00). A model may
suggest an ISO date, but it is only accepted if its month really appears in the quoted text.
Conflicting dates for the same item are never resolved by guessing and never go into the calendar.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
ORDINALS = {w: i for i, w in enumerate(
    ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth",
     "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth",
     "eighteenth", "nineteenth", "twentieth", "twenty-first", "twenty-second", "twenty-third",
     "twenty-fourth", "twenty-fifth", "twenty-sixth", "twenty-seventh", "twenty-eighth",
     "twenty-ninth", "thirtieth", "thirty-first"], start=1)}

_MONTH_RX = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DAY_RX = r"(\d{1,2})(?:st|nd|rd|th)?|(?:the\s+)?(" + "|".join(sorted(ORDINALS, key=len, reverse=True)) + r")"
DAY_MONTH = re.compile(rf"\b(?:{_DAY_RX})\s+(?:of\s+)?{_MONTH_RX}(?:,?\s+(\d{{4}}))?", re.I)
MONTH_DAY = re.compile(rf"\b{_MONTH_RX}\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?", re.I)
ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
TIME = re.compile(r"\b(noon|midday|midnight|(\d{1,2})[:.](\d{2})\s*(am|pm)?|(\d{1,2})\s*(am|pm))\b", re.I)


def _year_for(month: int, day: int, today: date) -> int:
    """No year given: the next time that day comes round (a deadline is in the future)."""
    try:
        candidate = date(today.year, month, day)
    except ValueError:
        return today.year
    return today.year if candidate >= today else today.year + 1


def _time_of(text: str) -> tuple[int, int] | None:
    m = TIME.search(text)
    if not m:
        return None
    word = m.group(1).lower()
    if word in ("noon", "midday"):
        return 12, 0
    if word == "midnight":
        return 23, 59
    if m.group(2):
        h, mi, ap = int(m.group(2)), int(m.group(3)), (m.group(4) or "").lower()
    else:
        h, mi, ap = int(m.group(5)), 0, m.group(6).lower()
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    return (h, mi) if 0 <= h < 24 and 0 <= mi < 60 else None


def parse_deadline(text: str, today: date | None = None) -> str | None:
    """Return 'YYYY-MM-DD' or 'YYYY-MM-DDTHH:MM' for the first date written in `text`, else None."""
    today = today or date.today()
    m = ISO.search(text)
    if m:
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    else:
        d = None
        m = DAY_MONTH.search(text)
        if m:
            day = int(m.group(1)) if m.group(1) else ORDINALS.get(m.group(2).lower().replace(" ", "-"), 0)
            month, year = MONTHS[m.group(3)[:3].lower()], m.group(4)
        else:
            m = MONTH_DAY.search(text)
            if not m:
                return None
            month, day, year = MONTHS[m.group(1)[:3].lower()], int(m.group(2)), m.group(3)
        try:
            d = date(int(year) if year else _year_for(month, day, today), month, day)
        except ValueError:
            return None
    t = _time_of(text)
    return f"{d.isoformat()}T{t[0]:02d}:{t[1]:02d}" if t else d.isoformat()


def accept_model_date(iso: str, quoted: str) -> str | None:
    """Accept a model-suggested ISO date only if its month name appears in the quoted text."""
    m = ISO.match(iso or "")
    if not m:
        return None
    try:
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    month_name = d.strftime("%b").lower()
    return d.isoformat() if month_name in quoted.lower() else None


def _ics_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def to_ics(items: list[dict]) -> str:
    """items: {item, when ('YYYY-MM-DD' or 'YYYY-MM-DDTHH:MM'), source, quote}. Confirmed deadlines only."""
    now = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Citewarden//deadlines//EN", "CALSCALE:GREGORIAN",
             "X-WR-CALNAME:Citewarden deadlines"]
    for it in items:
        uid = hashlib.sha1(f"{it['item']}|{it['when']}|{it.get('source', '')}".encode()).hexdigest()[:20]
        lines += ["BEGIN:VEVENT", f"UID:{uid}@citewarden", f"DTSTAMP:{now}"]
        if "T" in it["when"]:
            lines.append("DTSTART:" + it["when"].replace("-", "").replace(":", "") + "00")
        else:
            lines.append("DTSTART;VALUE=DATE:" + it["when"].replace("-", ""))
        lines += [f"SUMMARY:{_ics_escape('Due: ' + it['item'])}",
                  f"DESCRIPTION:{_ics_escape(it.get('quote', '') + ' (from ' + it.get('source', '') + ', via Citewarden)')}",
                  "BEGIN:VALARM", "TRIGGER:-P1D", "ACTION:DISPLAY", f"DESCRIPTION:{_ics_escape(it['item'])} tomorrow",
                  "END:VALARM", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"

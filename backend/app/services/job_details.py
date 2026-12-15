"""Best-effort extraction of salary and workplace (RTO) policy from job postings.

Structured board fields are preferred (Greenhouse pay ranges / "Location Type" metadata,
Lever salaryRange / workplaceType); otherwise we fall back to patterns in the description.
Anything we can't determine is left as None rather than guessed.
"""

import re
from dataclasses import dataclass

WORKPLACES = ("Onsite", "Hybrid", "Remote")


@dataclass
class Salary:
    min: int | None
    max: int | None
    currency: str = "USD"


@dataclass
class Workplace:
    type: str | None  # Onsite | Hybrid | Remote | None
    detail: str | None = None  # e.g. "3 days/week in office", or the sentence it came from


# --- salary ---------------------------------------------------------------

_AMOUNT = r"(\d{2,3}(?:,\d{3})+(?:\.\d+)?|\d{2,3}(?:\.\d+)?\s?[kK])"
_RANGE_RE = re.compile(r"\$\s?" + _AMOUNT + r"\s*(?:USD)?\s*(?:-|–|—|to)\s*\$?\s?" + _AMOUNT)
# "187,500 USD – 364,000 USD" (no dollar sign, e.g. Nvidia)
_USD_RANGE_RE = re.compile(_AMOUNT + r"\s*USD\s*(?:-|–|—|to)\s*" + _AMOUNT + r"\s*USD")


def _amount(s: str) -> int:
    s = s.replace(",", "").replace(" ", "")
    return int(float(s[:-1]) * 1000) if s[-1] in "kK" else int(float(s))


def salary_from_text(text: str) -> Salary | None:
    """Find a '$190,000 - $235,000' style annual range. Ignores hourly-looking numbers."""
    lows, highs = [], []
    for m in [*_RANGE_RE.finditer(text), *_USD_RANGE_RE.finditer(text)]:
        lo, hi = _amount(m.group(1)), _amount(m.group(2))
        if 20_000 <= lo <= hi <= 2_000_000:
            lows.append(lo)
            highs.append(hi)
    if not lows:
        return None
    # Postings often list one range per location; report the overall span.
    return Salary(min(lows), max(highs))


def salary_from_greenhouse(pay_ranges: list[dict] | None) -> Salary | None:
    ranges = [r for r in (pay_ranges or []) if r.get("min_cents") and r.get("max_cents")]
    if not ranges:
        return None
    return Salary(
        min(r["min_cents"] for r in ranges) // 100,
        max(r["max_cents"] for r in ranges) // 100,
        ranges[0].get("currency_type") or "USD",
    )


def salary_from_lever(salary_range: dict | None) -> Salary | None:
    if not salary_range or not salary_range.get("min"):
        return None
    if (salary_range.get("interval") or "per-year-salary") != "per-year-salary":
        return None  # hourly/monthly ranges aren't comparable in the table
    return Salary(
        int(salary_range["min"]),
        int(salary_range.get("max") or salary_range["min"]),
        salary_range.get("currency") or "USD",
    )


# --- workplace / RTO ------------------------------------------------------

_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_DAYS_RE = re.compile(
    r"\b(\d|one|two|three|four|five)\s*(?:\+\s*)?(?:or more\s+)?days?\s*(?:a|per|each|/)\s*week", re.I
)
_PCT_RE = re.compile(r"\b(\d{1,3})\s?%\s+of\s+(?:the|their|your)\s+time", re.I)
_HYBRID_RE = re.compile(
    r"\bhybrid\s+(?:policy|environment|work|working|schedule|model|role|position|arrangement|setup|office|expectations?)\b"
    r"|\b(?:in\s+)?a\s+hybrid\b(?!\s+(?:technical|of|between))",
    re.I,
)
_REMOTE_RE = re.compile(
    r"\b(?:fully|100%)\s+remote\b|\bremote[- ](?:first|friendly|eligible|ok)\b"
    r"|\b(?:or|be held|held|done|based)\s+remotely\b|\bremotely\s+(?:in|within|from)\s+the\s+(?:US|U\.S\.|United States)\b"
    r"|\bthis (?:role|position) is remote\b",
    re.I,
)
_ONSITE_RE = re.compile(
    r"\b(?:fully|100%)\s+(?:on[- ]?site|in[- ]office)\b|\bfive days (?:a|per) week in(?:\s+the)?\s+office\b",
    re.I,
)


def _sentence(text: str, start: int, end: int, limit: int = 200) -> str:
    left = max(text.rfind(". ", 0, start), text.rfind("\n", 0, start))
    right_candidates = [i for i in (text.find(". ", end), text.find("\n", end)) if i != -1]
    right = min(right_candidates) if right_candidates else len(text)
    s = text[left + 1 : right + 1].strip()
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _normalize_label(value: str | None) -> str | None:
    if not value:
        return None
    v = value.lower()
    if "hybrid" in v:
        return "Hybrid"
    if "remote" in v:
        return "Remote"
    if re.search(r"on[- ]?site|in[- ]office|office", v):
        return "Onsite"
    return None


def workplace_from(
    description: str,
    location: str | None = None,
    board_hint: str | None = None,
) -> Workplace:
    """Infer the RTO policy.

    Order: an explicit office-days / %-of-time statement in the description (most specific),
    then explicit hybrid/remote/onsite wording, then the board's structured field, then the location.
    """
    text = description or ""
    loc_remote = bool(location and "remote" in location.lower())

    if m := _DAYS_RE.search(text):
        days = _NUM.get(m.group(1).lower(), None) or int(m.group(1))
        window = text[max(0, m.start() - 120) : m.end() + 60].lower()
        if "office" in window or "onsite" in window or "on-site" in window or "in person" in window:
            kind = "Onsite" if days >= 5 else "Hybrid"
            return Workplace(kind, f"{days} days/week in office" + (" (or remote)" if loc_remote else ""))

    if m := _PCT_RE.search(text):
        window = text[max(0, m.start() - 150) : m.end() + 30].lower()
        if "office" in window:
            return Workplace("Hybrid", f"{m.group(1)}% of time in office")

    if m := _ONSITE_RE.search(text):
        return Workplace("Onsite", _sentence(text, m.start(), m.end()))
    if m := _HYBRID_RE.search(text):
        return Workplace("Hybrid", _sentence(text, m.start(), m.end()))
    if m := _REMOTE_RE.search(text):
        return Workplace("Remote", _sentence(text, m.start(), m.end()))

    if label := _normalize_label(board_hint):
        return Workplace(label, f"Job board: {board_hint}")
    if loc_remote:
        return Workplace("Remote", f"Location: {location}")
    return Workplace(None)


def greenhouse_workplace_hint(metadata: list[dict] | None) -> str | None:
    """Value of a custom field like 'Location Type' / 'Workplace Type' / 'Remote Status'."""
    for m in metadata or []:
        name = str(m.get("name") or "")
        if re.search(r"location type|workplace|remote|work arrangement|office", name, re.I):
            value = m.get("value")
            if isinstance(value, list):
                value = ", ".join(map(str, value))
            if value:
                return str(value)
    return None

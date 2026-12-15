"""Filter fetched postings by the user's search criteria (see criteria.py)."""

import re

from app.schemas import JobPosting
from app.services.criteria import REGIONS, SearchCriteria, load_criteria

# Locations that make a "Remote" posting non-US, unless a US marker is also present.
_NON_US = (
    "canada", "toronto", "vancouver", "montreal", "brazil", "sao paulo", "mexico", "argentina",
    "colombia", "united kingdom", "uk", "london", "ireland", "dublin", "germany", "berlin",
    "munich", "france", "paris", "netherlands", "amsterdam", "spain", "madrid", "portugal",
    "poland", "sweden", "switzerland", "zurich", "israel", "tel aviv", "india", "bangalore",
    "bengaluru", "hyderabad", "japan", "tokyo", "korea", "seoul", "singapore", "australia",
    "sydney", "china", "taiwan", "philippines", "emea", "apac", "latam", "europe",
)
_US_MARKER_RE = re.compile(r"\b(?:us|usa|u\.s\.|united states|america)\b")

_LEVEL_RANK = {"any": None, "senior": 1, "staff": 2, "principal": 3}


def _words_regex(terms: list[str]) -> re.Pattern[str] | None:
    if not terms:
        return None
    return re.compile(r"\b(?:" + "|".join(re.escape(_normalize(t)) for t in terms) + r")\b")


def _normalize(text: str) -> str:
    # "Engineer,Infra" / "Full-Stack" -> plain space-separated lowercase words
    return re.sub(r"[^a-z0-9+]+", " ", text.lower()).strip()


def title_level(title: str) -> int | None:
    """-1 entry, 1 senior, 2 staff, 3 principal; None when the title states no level."""
    t = _normalize(title).replace("member of technical staff", " ")
    if re.search(r"\b(?:principal|distinguished|fellow)\b", t):
        return 3
    if re.search(r"\bstaff\b", t):
        return 2
    if re.search(r"\b(?:senior|sr|lead)\b", t):
        return 1
    if re.search(r"\b(?:junior|jr|associate|entry|new grad|graduate|early career|intern|internship)\b", t):
        return -1
    return None


def _is_us_remote(location: str) -> bool:
    loc = location.lower()
    if "remote" not in loc:
        return False
    if _US_MARKER_RE.search(loc):
        return True
    return not any(re.search(rf"\b{re.escape(c)}\b", loc) for c in _NON_US)


class _Matcher:
    def __init__(self, c: SearchCriteria) -> None:
        self.c = c
        self.region_terms = tuple(t for r in c.regions for t in REGIONS[r][1])
        self.remote_us = "remote_us" in c.regions
        self.role_re = _words_regex(c.role_keywords)
        self.exclude_re = _words_regex(c.exclude_keywords)
        self.min_rank = _LEVEL_RANK[c.min_level]

    def location(self, location: str | None) -> bool:
        if not location:
            return self.c.include_unknown_location
        loc = location.lower()
        if self.remote_us and _is_us_remote(loc):
            return True
        return any(term in loc for term in self.region_terms)

    def role(self, title: str) -> bool:
        t = _normalize(title)
        if self.role_re and not self.role_re.search(t):
            return False
        return not (self.exclude_re and self.exclude_re.search(t))

    def level(self, title: str) -> bool:
        if self.min_rank is None:
            return True
        lvl = title_level(title)
        if lvl is None:
            return self.c.include_unleveled
        return lvl >= self.min_rank

    def workplace(self, workplace: str | None) -> bool:
        if workplace is None:
            return self.c.include_unknown_workplace
        return workplace in self.c.workplaces

    def salary(self, job: JobPosting) -> bool:
        if not self.c.min_salary:
            return True
        top = job.salary_max or job.salary_min
        if top is None:
            return self.c.include_unknown_salary
        return top >= self.c.min_salary

    def __call__(self, job: JobPosting) -> bool:
        return (
            self.role(job.title)
            and self.level(job.title)
            and self.location(job.location)
            and self.workplace(job.workplace)
            and self.salary(job)
        )


def title_matcher(criteria: SearchCriteria):
    """Title-only check (target role, excluded words, level), for boards where details cost a request."""
    m = _Matcher(criteria)
    return lambda title: m.role(title) and m.level(title)


def filter_jobs(
    jobs_by_company: dict[str, list[JobPosting]],
    criteria: SearchCriteria | None = None,
) -> list[tuple[str, JobPosting]]:
    """Return (company, job) pairs that match the search criteria (saved criteria by default)."""
    match = _Matcher(criteria or load_criteria())
    return [(company, job) for company, jobs in jobs_by_company.items() for job in jobs if match(job)]

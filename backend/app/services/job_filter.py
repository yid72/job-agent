from app.schemas import JobPosting

BAY_AREA_TERMS = {
    "san francisco", "sf", "sunnyvale", "san jose", "santa clara",
    "redwood city", "mountain view", "palo alto", "menlo park",
    "foster city", "san mateo", "oakland", "berkeley", "emeryville",
    "south san francisco", "burlingame", "belmont", "bay area",
    "fremont", "hayward", "pleasanton", "cupertino", "milpitas",
    "campbell", "los altos", "los gatos", "saratoga", "san leandro",
}

SEATTLE_TERMS = {
    "seattle", "bellevue", "redmond", "kirkland", "bothell",
    "renton", "kent", "tukwila", "burien", "federal way",
    "issaquah", "sammamish", "mercer island", "puget sound",
}

# Title fragments that disqualify a job
_SKIP_TITLE = {
    "intern", "internship", "entry level", "entry-level",
    "junior", " manager", " director", " vp ", "vice president",
    "head of", "chief ", " cto", " ceo", " coo", " cpo",
    "recruiter", "recruiting", "talent",
}

# Title or description fragments that flag a non-engineering role
_SKIP_ROLE = {
    " sales", "account executive", "account manager",
    "marketing", "content writer", "copywriter",
    " legal", "attorney", "counsel",
    "finance", "accountant", "accounting", "controller",
    "human resources", " hr ", "benefits",
    "office manager", "executive assistant", "administrative",
    "customer success", "customer support", "technical support",
    "business development", "biz dev",
    "public relations", " pr ",
}


def _loc_match(location: str | None) -> bool:
    """True if location is Bay Area, Seattle, Remote, or unspecified."""
    if not location:
        return True
    loc = location.lower()
    if "remote" in loc:
        return True
    for term in BAY_AREA_TERMS | SEATTLE_TERMS:
        if term in loc:
            return True
    return False


def _role_match(title: str) -> bool:
    """True if the title looks like a target engineering/AI role."""
    t = title.lower()
    for skip in _SKIP_TITLE | _SKIP_ROLE:
        if skip in t:
            return False
    return True


def filter_jobs(
    jobs_by_company: dict[str, list[JobPosting]],
) -> list[tuple[str, JobPosting]]:
    """Return (company, job) pairs that pass location and role filters."""
    result: list[tuple[str, JobPosting]] = []
    for company, jobs in jobs_by_company.items():
        for job in jobs:
            if _loc_match(job.location) and _role_match(job.title):
                result.append((company, job))
    return result

"""User-editable search criteria (locations, level, workplace, salary, roles), stored as JSON.

Used by job_filter for both /search and the agent's search_jobs tool.
"""

import json
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.config import settings

Workplace = Literal["Onsite", "Hybrid", "Remote"]
Level = Literal["any", "senior", "staff", "principal"]

# Region id -> (label, location substrings). "remote_us" is handled specially in job_filter.
REGIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    "bay_area": ("SF Bay Area", (
        "san francisco", "sf", "sunnyvale", "san jose", "santa clara",
        "redwood city", "mountain view", "palo alto", "menlo park",
        "foster city", "san mateo", "oakland", "berkeley", "emeryville",
        "south san francisco", "burlingame", "belmont", "bay area",
        "fremont", "hayward", "pleasanton", "cupertino", "milpitas",
        "campbell", "los altos", "los gatos", "saratoga", "san leandro",
    )),
    "seattle": ("Seattle area", (
        "seattle", "bellevue", "redmond", "kirkland", "bothell",
        "renton", "kent", "tukwila", "burien", "federal way",
        "issaquah", "sammamish", "mercer island", "puget sound",
    )),
    "new_york": ("New York area", ("new york", "nyc", "brooklyn", "manhattan", "jersey city", "hoboken")),
    "los_angeles": ("Los Angeles area", ("los angeles", "santa monica", "culver city", "playa vista", "pasadena", "irvine")),
    "boston": ("Boston area", ("boston", "cambridge, ma", "somerville")),
    "austin": ("Austin", ("austin",)),
    "remote_us": ("Remote (US)", ()),
}

LEVELS: dict[str, str] = {
    "any": "Any level",
    "senior": "Senior and above",
    "staff": "Staff and above",
    "principal": "Principal and above",
}

DEFAULT_ROLE_KEYWORDS = [
    "software engineer",
    "software engineering",
    "software developer",
    "ai engineer",
    "applied ai engineer",
    "forward deployed engineer",
    "fde",
    "member of technical staff",
]

DEFAULT_EXCLUDE_KEYWORDS = [
    "intern", "internship", "entry level", "new grad", "junior",
    "manager", "director", "vp", "vice president", "head of", "chief",
    "cto", "ceo", "coo", "cpo",
    "recruiter", "recruiting",
]


class SearchCriteria(BaseModel):
    regions: list[str] = Field(default_factory=lambda: ["bay_area", "seattle", "remote_us"])
    include_unknown_location: bool = True

    min_level: Level = "senior"
    include_unleveled: bool = True  # titles like "Software Engineer, API" that state no level

    workplaces: list[Workplace] = Field(default_factory=lambda: ["Onsite", "Hybrid", "Remote"])
    include_unknown_workplace: bool = True

    min_salary: int | None = Field(default=None, ge=0)  # annual; compared with the top of the range
    include_unknown_salary: bool = True

    max_per_company: int = Field(default=20, ge=1, le=200)  # top-ranked roles kept per company

    role_keywords: list[str] = Field(default_factory=lambda: list(DEFAULT_ROLE_KEYWORDS))
    exclude_keywords: list[str] = Field(default_factory=lambda: list(DEFAULT_EXCLUDE_KEYWORDS))

    @field_validator("regions")
    @classmethod
    def _known_regions(cls, v: list[str]) -> list[str]:
        unknown = [r for r in v if r not in REGIONS]
        if unknown:
            raise ValueError(f"Unknown regions: {unknown}. Choose from: {list(REGIONS)}")
        return list(dict.fromkeys(v))

    @field_validator("role_keywords", "exclude_keywords")
    @classmethod
    def _clean_keywords(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(k.strip().lower() for k in v if k.strip()))

    def summary(self) -> str:
        """One readable paragraph, for the agent's system prompt."""
        regions = ", ".join(REGIONS[r][0] for r in self.regions) or "any"
        salary = f"${self.min_salary:,}+" if self.min_salary else "any"
        return (
            f"Locations: {regions}. Level: {LEVELS[self.min_level]}"
            f"{' (titles without a level allowed)' if self.include_unleveled else ''}. "
            f"Workplace: {', '.join(self.workplaces) or 'any'}. Minimum salary: {salary}. "
            f"Target roles: {', '.join(self.role_keywords)}. Excluded title words: {', '.join(self.exclude_keywords)}."
        )


def load_criteria() -> SearchCriteria:
    path = settings.criteria_file
    if not path.exists():
        return SearchCriteria()
    return SearchCriteria.model_validate_json(path.read_text())


def save_criteria(criteria: SearchCriteria) -> None:
    settings.criteria_file.write_text(json.dumps(criteria.model_dump(), indent=2))

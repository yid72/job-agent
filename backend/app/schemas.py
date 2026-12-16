from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator


class JobPosting(BaseModel):
    title: str
    url: str
    location: str | None = None
    description: str = ""
    salary_min: int | None = None  # annual
    salary_max: int | None = None
    salary_currency: str | None = None
    workplace: str | None = None  # Onsite | Hybrid | Remote
    workplace_detail: str | None = None
    posted_at: str | None = None  # YYYY-MM-DD, as reported by the job board


class MatchResult(BaseModel):
    job: JobPosting
    similarity: float
    reason: str | None = None


class MatchResponse(BaseModel):
    company: str
    resume_file: str
    total_jobs_found: int
    matches: list[MatchResult]


class Company(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    job_site_url: str

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name can't be blank.")
        return v

    @field_validator("job_site_url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        return check_job_site_url(v)


class CompanyUpdate(BaseModel):
    """Fields to change; omitted fields stay as they are."""
    name: str | None = Field(default=None, min_length=1, max_length=100)
    job_site_url: str | None = None
    category: str | None = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("Name can't be blank.")
        return v.strip() if v else v

    @field_validator("job_site_url")
    @classmethod
    def _check_url(cls, v: str | None) -> str | None:
        return check_job_site_url(v) if v is not None else v


def check_job_site_url(v: str) -> str:
    v = v.strip()
    parsed = urlparse(v)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Job site URL must be a full http(s) URL, e.g. https://boards.greenhouse.io/acme")
    return v


# --- search ---

class SearchJobResult(BaseModel):
    company: str
    job: JobPosting
    similarity: float
    reason: str | None = None


class SearchResponse(BaseModel):
    companies_searched: int
    companies_failed: list[str]
    failure_reasons: dict[str, str] = {}
    total_jobs_scraped: int
    total_jobs_after_filter: int
    top_k: int
    results: list[SearchJobResult]


class StoredJob(BaseModel):
    id: str
    company: str
    title: str
    url: str
    location: str | None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str | None = None
    workplace: str | None = None
    workplace_detail: str | None = None
    posted_at: str | None = None  # YYYY-MM-DD, as reported by the job board
    similarity: float | None
    reason: str | None
    status: str
    found_at: str


class JobStatusUpdate(BaseModel):
    status: str  # new | seen | applied | dismissed | closed

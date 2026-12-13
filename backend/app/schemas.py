from pydantic import BaseModel


class JobPosting(BaseModel):
    title: str
    url: str
    location: str | None = None
    description: str = ""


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
    name: str
    job_site_url: str


# --- search ---

class SearchJobResult(BaseModel):
    company: str
    job: JobPosting
    similarity: float
    reason: str | None = None


class SearchResponse(BaseModel):
    companies_searched: int
    companies_failed: list[str]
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
    similarity: float | None
    reason: str | None
    status: str
    found_at: str


class JobStatusUpdate(BaseModel):
    status: str  # new | seen | applied | dismissed

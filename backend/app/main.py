import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agent.runner import AgentService
from app.config import settings
from app.schemas import (
    Company,
    CompanyUpdate,
    JobStatusUpdate,
    MatchResponse,
    SearchResponse,
    StoredJob,
)
from app.services.careers_site import careers_sites
from app.services.company_store import VALID_CATEGORIES
from app.services.criteria import LEVELS, REGIONS, SearchCriteria, load_criteria, save_criteria
from app.services import company_store
from app.services.job_scraper import fetch_jobs
from app.services.job_store import JobStore, VALID_STATUSES
from app.services.matcher import match_jobs
from app.services.resume_parser import load_resume
from app.services.search_agent import run_search
from app.services.usage_tracker import UsageTracker

tracker = UsageTracker()
store = JobStore(settings.job_db_file)
agent = AgentService(store, tracker)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Seed the curated company list on first startup, so companies removed later stay removed.
    if not company_store.list_all():
        _load_defaults()
    yield


app = FastAPI(title="Job Agent", version="0.2.0", lifespan=lifespan)


# ---------------------------------------------------------------------------
# Existing: single-company match
# ---------------------------------------------------------------------------

@app.get("/match", response_model=MatchResponse)
async def match(
    company: str | None = Query(None),
    job_site_url: str | None = Query(None),
    top_k: int = Query(5, ge=1, le=50),
    rerank: bool = Query(True),
) -> MatchResponse:
    if company and job_site_url:
        raise HTTPException(400, "Provide either 'company' or 'job_site_url', not both.")
    if not company and not job_site_url:
        raise HTTPException(400, "Provide 'company' or 'job_site_url'.")

    url = company_store.get_url(company) if company else job_site_url
    if company and url is None:
        raise HTTPException(404, f"Company '{company}' not found.")
    label = company or url

    try:
        resume_file, resume_text = load_resume(settings.resume_dir)
    except FileNotFoundError as e:
        raise HTTPException(422, str(e))

    jobs = await fetch_jobs(url)
    if not jobs:
        raise HTTPException(404, "No job postings found at the provided URL.")

    matches = await match_jobs(
        resume_text=resume_text, jobs=jobs, top_k=top_k, rerank=rerank, tracker=tracker
    )
    return MatchResponse(
        company=label, resume_file=resume_file,
        total_jobs_found=len(jobs), matches=matches,
    )


# ---------------------------------------------------------------------------
# Company management
# ---------------------------------------------------------------------------

@app.get("/companies")
def list_companies(
    category: str | None = Query(None, description="Filter by category: ai | fintech | other"),
) -> dict:
    if category:
        if category not in VALID_CATEGORIES:
            raise HTTPException(400, f"Invalid category. Choose from: {', '.join(VALID_CATEGORIES)}")
        return company_store.list_by_category(category)
    return company_store.list_all_with_meta()


@app.get("/companies/careers-sites")
async def companies_careers_sites() -> dict[str, str | None]:
    """{company: host its job links point to}, e.g. coinbase -> coinbase.com (jobs via Greenhouse)."""
    return await careers_sites(company_store.list_all())


@app.post("/companies", status_code=201)
def add_company(
    body: Company,
    category: str = Query("other", description="ai | fintech | other"),
) -> dict:
    _check_category(category)
    if company_store.get_url(body.name) is not None:
        raise HTTPException(409, f"Company '{body.name}' already exists.")
    company_store.add(body.name, body.job_site_url, category)
    return {"added": body.name.lower(), "category": category}


@app.patch("/companies/{name}")
def update_company(name: str, body: CompanyUpdate) -> dict:
    """Rename a company or change its job site URL or category. Saved jobs follow a rename."""
    if company_store.get_url(name) is None:
        raise HTTPException(404, f"Company '{name}' not found.")
    if body.category is not None:
        _check_category(body.category)
    if body.name and body.name.lower() != name.lower() and company_store.get_url(body.name) is not None:
        raise HTTPException(409, f"Company '{body.name}' already exists.")
    key = company_store.update(name, body.name, body.job_site_url, body.category)
    if key != name.lower():
        store.rename_company(name, key)
    return {"name": key, **company_store.list_all_with_meta()[key]}


@app.delete("/companies/{name}")
def delete_company(name: str) -> dict:
    """Remove a company from the list. Its saved jobs stay in the database."""
    if not company_store.remove(name):
        raise HTTPException(404, f"Company '{name}' not found.")
    return {"removed": name.lower()}


def _check_category(category: str) -> None:
    if category not in VALID_CATEGORIES:
        raise HTTPException(400, f"Invalid category. Choose from: {', '.join(sorted(VALID_CATEGORIES))}")


@app.post("/companies/load-defaults", status_code=201)
def load_default_companies(
    overwrite: bool = Query(False),
    category: str | None = Query(None, description="Load only one category: ai | fintech | other"),
) -> dict:
    """Bulk-load the curated company list. Optionally filter to one category."""
    if category and category not in VALID_CATEGORIES:
        raise HTTPException(400, f"Invalid category. Choose from: {', '.join(VALID_CATEGORIES)}")
    return _load_defaults(overwrite, category)


def _load_defaults(overwrite: bool = False, category: str | None = None) -> dict:
    data = json.loads(settings.target_companies_file.read_text())
    existing = company_store.list_all()
    added, skipped = [], []
    for c in data["companies"]:
        if category and c.get("category") != category:
            continue
        key = c["name"].lower()
        if key in existing and not overwrite:
            skipped.append(c["name"])
        else:
            company_store.add(c["name"], c["job_site_url"], c.get("category", "other"))
            added.append(c["name"])
    return {"added": added, "skipped": skipped}


# ---------------------------------------------------------------------------
# Search criteria (used by /search and the agent)
# ---------------------------------------------------------------------------

@app.get("/criteria")
def get_criteria() -> dict:
    return {
        "criteria": load_criteria().model_dump(),
        "defaults": SearchCriteria().model_dump(),
        "regions": [{"id": k, "label": label} for k, (label, _) in REGIONS.items()],
        "levels": [{"id": k, "label": v} for k, v in LEVELS.items()],
    }


@app.put("/criteria")
def put_criteria(body: SearchCriteria) -> dict:
    save_criteria(body)
    return body.model_dump()


# ---------------------------------------------------------------------------
# Search agent: scan all companies, filter, rank, persist
# ---------------------------------------------------------------------------

@app.get("/search", response_model=SearchResponse)
async def search(
    top_k: int = Query(20, ge=1, le=100),
    rerank: bool = Query(True),
    company: str | None = Query(None, description="Search a single saved company by name"),
    category: str | None = Query(None, description="Limit search to one category: ai | fintech | other"),
) -> SearchResponse:
    """Search jobs across saved companies, optionally scoped to one company or category."""
    if company and category:
        raise HTTPException(400, "Provide either 'company' or 'category', not both.")
    if category and category not in VALID_CATEGORIES:
        raise HTTPException(400, f"Invalid category. Choose from: {', '.join(VALID_CATEGORIES)}")

    if company:
        url = company_store.get_url(company)
        if url is None:
            raise HTTPException(404, f"Company '{company}' not found. Add it via POST /companies.")
        companies = {company.lower(): url}
    elif category:
        companies = company_store.list_by_category(category)
    else:
        companies = company_store.list_all()

    if not companies:
        raise HTTPException(
            400,
            "No companies saved. Add companies via POST /companies or load defaults via POST /companies/load-defaults.",
        )

    try:
        _, resume_text = load_resume(settings.resume_dir)
    except FileNotFoundError as e:
        raise HTTPException(422, str(e))

    return await run_search(
        companies=companies,
        resume_text=resume_text,
        top_k=top_k,
        rerank=rerank,
        tracker=tracker,
        store=store,
    )


@app.get("/search/results", response_model=list[StoredJob])
def search_results(
    status: str | None = Query(None, description="Filter: new | seen | applied | dismissed | closed (omit = all but closed)"),
    company: str | None = Query(None, description="Filter by saved company name"),
) -> list[StoredJob]:
    """Return previously found jobs from the database."""
    if status and status not in VALID_STATUSES:
        raise HTTPException(400, f"Invalid status. Choose from: {', '.join(VALID_STATUSES)}")
    return [StoredJob(**row) for row in store.all_jobs(status, company)]


@app.get("/search/last")
def last_search(company: str = Query(..., description="Saved company name")) -> dict:
    """When this company was last searched: {searched_at (UTC ISO) | null, jobs_fetched, error}."""
    return store.last_search(company) or {"company": company.lower(), "searched_at": None}


@app.get("/search/stats")
def search_stats() -> dict:
    return store.stats()


# ---------------------------------------------------------------------------
# Job status management
# ---------------------------------------------------------------------------

@app.patch("/jobs/{job_id}/status")
def update_job_status(job_id: str, body: JobStatusUpdate) -> dict:
    """Update a job's status: new | seen | applied | dismissed | closed."""
    if body.status not in VALID_STATUSES:
        raise HTTPException(400, f"Invalid status. Choose from: {', '.join(VALID_STATUSES)}")
    if not store.update_status(job_id, body.status):
        raise HTTPException(404, f"Job '{job_id}' not found.")
    return {"id": job_id, "status": body.status}


# ---------------------------------------------------------------------------
# Agent: Claude decides which tools to call
# ---------------------------------------------------------------------------

class AgentChatRequest(BaseModel):
    message: str = Field(min_length=1)
    session_id: str | None = None


@app.post("/agent/chat")
async def agent_chat(body: AgentChatRequest) -> StreamingResponse:
    """Run one agent turn. Streams Server-Sent Events: text, tool_call, tool_result, error, done.

    Pass the session_id from the `done` event to continue the conversation.
    """
    session = agent.get_or_create(body.session_id)

    async def events():
        yield _sse({"type": "session", "session_id": session.id})
        async for event in agent.run_turn(session, body.message):
            yield _sse(event)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.delete("/agent/sessions/{session_id}")
def agent_delete_session(session_id: str) -> dict:
    if not agent.delete(session_id):
        raise HTTPException(404, f"Session '{session_id}' not found.")
    return {"deleted": session_id}


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------

@app.get("/usage")
def usage() -> dict:
    return tracker.summary()


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}

"""Tools the job agent can call. Each wraps an existing service.

Tools are built per session (`build_tools`) so they share an `AgentContext`:
postings fetched by `search_jobs` stay available to `get_job_details` / `save_job`
for later turns in the same conversation.
"""

import asyncio
import json
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from anthropic import beta_async_tool
from anthropic.lib.tools import ToolError

from app.config import settings
from app.schemas import JobPosting, MatchResult
from app.services import company_store
from app.services.job_filter import filter_jobs
from app.services.job_scraper import fetch_jobs
from app.services.job_store import JobStore, job_id as make_job_id
from app.services.matcher import embed_and_rank
from app.services.resume_parser import load_resume

Category = Literal["ai", "fintech", "other"]
Status = Literal["new", "seen", "applied", "dismissed", "closed"]

MAX_DESCRIPTION_CHARS = 8000
MAX_RESUME_CHARS = 15000


@dataclass
class FoundJob:
    company: str
    posting: JobPosting
    score: float


@dataclass
class AgentContext:
    store: JobStore
    found: dict[str, FoundJob] = field(default_factory=dict)  # job_id -> job seen this session


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _salary_text(job) -> str | None:
    """'USD 190,000-235,000' from a JobPosting or a stored-job row (dict)."""
    get = job.get if isinstance(job, dict) else lambda k: getattr(job, k)
    lo, hi = get("salary_min"), get("salary_max")
    if lo is None:
        return None
    return f"{get('salary_currency') or 'USD'} {lo:,}-{hi:,}" if hi and hi != lo else f"{get('salary_currency') or 'USD'} {lo:,}"


def build_tools(ctx: AgentContext) -> list:
    @beta_async_tool
    async def list_companies(category: Category | None = None) -> str:
        """List the saved target companies the agent can search.

        Args:
            category: Optional filter: ai, fintech, or other.
        """
        companies = company_store.list_all_with_meta()
        rows = [
            {"name": name, "category": meta.get("category")}
            for name, meta in companies.items()
            if category is None or meta.get("category") == category
        ]
        return _dump(rows)

    @beta_async_tool
    async def search_jobs(
        companies: list[str] | None = None,
        category: Category | None = None,
        focus: str | None = None,
        apply_default_filters: bool = True,
        top_k: int = 15,
    ) -> str:
        """Fetch live postings from company job boards, filter them, and rank them against the resume.

        Returns the top matches with a job_id you can pass to get_job_details or save_job.
        Results are NOT saved to the user's list until you call save_job.

        Args:
            companies: Company names from list_companies. Omit to search every saved company (or the category).
            category: Search only companies in this category. Ignored when companies is given.
            focus: Short text describing what to prioritize, e.g. "AI infrastructure, LLM serving". Blended with the resume for ranking.
            apply_default_filters: Apply the user's saved search criteria (locations, level, workplace, salary, target roles). Set false to see everything.
            top_k: How many ranked results to return (1-50).
        """
        top_k = max(1, min(top_k, 50))
        if companies:
            targets: dict[str, str] = {}
            unknown = []
            for name in companies:
                url = company_store.get_url(name)
                if url is None:
                    unknown.append(name)
                else:
                    targets[name.lower()] = url
            if unknown:
                raise ToolError(f"Unknown companies: {unknown}. Call list_companies for valid names.")
        elif category:
            targets = company_store.list_by_category(category)
        else:
            targets = company_store.list_all()
        if not targets:
            raise ToolError("No companies to search.")

        async def fetch_one(name: str, url: str):
            try:
                return name, await fetch_jobs(url), None
            except Exception as exc:  # one bad board shouldn't sink the search
                return name, [], f"{type(exc).__name__}: {exc}"

        results = await asyncio.gather(*(fetch_one(n, u) for n, u in targets.items()))
        for name, jobs, err in results:
            ctx.store.record_search(name, None if err else len(jobs), err)
        by_company = {name: jobs for name, jobs, err in results if err is None}
        for name, jobs in by_company.items():
            if jobs:  # keep the tracked list free of postings that were taken down
                ctx.store.sync_company(name, jobs)
        failed = {name: err for name, _, err in results if err is not None}
        total = sum(len(j) for j in by_company.values())

        if apply_default_filters:
            pairs = filter_jobs(by_company)
        else:
            pairs = [(c, j) for c, jobs in by_company.items() for j in jobs]

        summary = {
            "companies_searched": len(targets),
            "companies_failed": failed,
            "postings_fetched": total,
            "postings_after_filter": len(pairs),
        }
        if not pairs:
            return _dump({**summary, "results": []})

        _, resume_text = load_resume(settings.resume_dir)
        # Focus goes first: the embedding model truncates long inputs.
        query = f"{focus}\n\n{resume_text}" if focus else resume_text
        company_by_url = {j.url: c for c, j in pairs}
        ranked = await asyncio.to_thread(
            embed_and_rank, query, [j for _, j in pairs], top_k
        )

        out = []
        for posting, score in ranked:
            jid = make_job_id(posting.url)
            company = company_by_url[posting.url]
            ctx.found[jid] = FoundJob(company, posting, score)
            out.append({
                "job_id": jid,
                "company": company,
                "title": posting.title,
                "location": posting.location,
                "score": round(score, 3),
                "salary": _salary_text(posting),
                "workplace": posting.workplace,
                "posted": posting.posted_at,
                "url": posting.url,
            })
        return _dump({**summary, "results": out})

    @beta_async_tool
    async def get_job_details(job_id: str) -> str:
        """Get the full description of a job returned by search_jobs in this conversation.

        Args:
            job_id: The job_id from search_jobs results.
        """
        found = ctx.found.get(job_id)
        if found is None:
            raise ToolError(
                "Unknown job_id in this session. Run search_jobs first, "
                "or use web_fetch on the job's URL if you have it."
            )
        p = found.posting
        desc = p.description
        if len(desc) > MAX_DESCRIPTION_CHARS:
            desc = desc[:MAX_DESCRIPTION_CHARS] + " …[truncated]"
        return _dump({
            "job_id": job_id, "company": found.company, "title": p.title,
            "location": p.location, "url": p.url,
            "salary": _salary_text(p), "workplace": p.workplace, "workplace_detail": p.workplace_detail,
            "posted": p.posted_at,
            "description": desc,
        })

    @beta_async_tool
    async def save_job(job_id: str, reason: str) -> str:
        """Save a job to the user's tracked list (status 'new') with your reason it fits.

        Only save jobs you have judged a genuine fit. Re-saving updates the reason and keeps the user's status.

        Args:
            job_id: The job_id from search_jobs results.
            reason: One or two sentences on why it fits, including any concerns (e.g. RTO policy).
        """
        found = ctx.found.get(job_id)
        if found is None:
            raise ToolError("Unknown job_id in this session. Run search_jobs first.")
        ctx.store.upsert(
            found.company,
            MatchResult(job=found.posting, similarity=found.score, reason=reason),
            source="agent",
        )
        return _dump({"saved": job_id})

    @beta_async_tool
    async def list_saved_jobs(
        status: Status | None = None,
        company: str | None = None,
        limit: int = 30,
    ) -> str:
        """List jobs already in the user's tracked list.

        Args:
            status: Filter by status: new, seen, applied, dismissed, or closed (no longer posted). Omit to list all but closed.
            company: Filter by company name.
            limit: Maximum rows to return (1-100).
        """
        rows = ctx.store.all_jobs(status, company)[: max(1, min(limit, 100))]
        return _dump([
            {k: r[k] for k in ("id", "company", "title", "location", "workplace", "posted_at", "status", "reason", "url")}
            | {"salary": _salary_text(r)}
            for r in rows
        ])

    @beta_async_tool
    async def update_job_status(job_id: str, status: Status) -> str:
        """Change the status of a tracked job. Only do this when the user asks.

        Args:
            job_id: The job's id (from list_saved_jobs or search_jobs).
            status: new, seen, applied, or dismissed.
        """
        if not ctx.store.update_status(job_id, status):
            raise ToolError(f"No tracked job with id {job_id}. Save it first with save_job.")
        return _dump({"id": job_id, "status": status})

    @beta_async_tool
    async def get_resume() -> str:
        """Read the user's current resume text."""
        name, text = load_resume(settings.resume_dir)
        if len(text) > MAX_RESUME_CHARS:
            text = text[:MAX_RESUME_CHARS] + " …[truncated]"
        return _dump({"file": name, "text": text})

    @beta_async_tool
    async def remember_preference(note: str) -> str:
        """Persist a durable job-search preference the user stated, for future conversations.

        Use for lasting preferences ("no crypto companies", "OK with hybrid in Seattle"), not one-off requests.

        Args:
            note: The preference, as one self-contained sentence.
        """
        note = " ".join(note.split())
        if not note:
            raise ToolError("Empty note.")
        settings.memory_dir.mkdir(parents=True, exist_ok=True)
        path = settings.memory_dir / "agent_notes.md"
        with path.open("a", encoding="utf-8") as f:
            f.write(f"- ({date.today().isoformat()}) {note}\n")
        return _dump({"remembered": note})

    tools: list = [
        list_companies,
        search_jobs,
        get_job_details,
        save_job,
        list_saved_jobs,
        update_job_status,
        get_resume,
        remember_preference,
    ]
    if settings.agent_web_tools:
        tools += [
            {"type": "web_search_20260209", "name": "web_search", "max_uses": 5},
            {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 5},
        ]
    return tools

import asyncio

from app.schemas import JobPosting, MatchResult, SearchJobResult, SearchResponse
from app.services.job_filter import filter_jobs
from app.services.job_scraper import fetch_jobs
from app.services.job_store import JobStore
from app.services.matcher import embed_and_rank, rerank_with_llm
from app.services.usage_tracker import UsageTracker


async def _fetch_one(
    company: str, url: str
) -> tuple[str, list[JobPosting], str | None]:
    try:
        jobs = await fetch_jobs(url)
        return company, jobs, None
    except Exception as exc:
        return company, [], str(exc)


async def run_search(
    companies: dict[str, str],
    resume_text: str,
    top_k: int,
    rerank: bool,
    tracker: UsageTracker,
    store: JobStore,
) -> SearchResponse:
    if not companies:
        return SearchResponse(
            companies_searched=0,
            companies_failed=[],
            total_jobs_scraped=0,
            total_jobs_after_filter=0,
            top_k=top_k,
            results=[],
        )

    # Fetch all companies in parallel
    fetch_results = await asyncio.gather(
        *[_fetch_one(name, url) for name, url in companies.items()]
    )

    jobs_by_company: dict[str, list[JobPosting]] = {}
    failed: list[str] = []
    reasons: dict[str, str] = {}
    total_scraped = 0

    for company, jobs, error in fetch_results:
        if error is not None:
            failed.append(company)
            reasons[company] = error
        else:
            jobs_by_company[company] = jobs
            total_scraped += len(jobs)
            # An empty result more likely means the scraper broke than that every job closed.
            if jobs:
                store.sync_company(company, jobs)

    # Filter by location and role
    filtered: list[tuple[str, JobPosting]] = filter_jobs(jobs_by_company)
    if not filtered:
        return SearchResponse(
            companies_searched=len(companies),
            companies_failed=failed,
            failure_reasons=reasons,
            total_jobs_scraped=total_scraped,
            total_jobs_after_filter=0,
            top_k=top_k,
            results=[],
        )

    url_to_company = {job.url: company for company, job in filtered}
    jobs_list = [job for _, job in filtered]

    # Stage 1: embedding rank
    fetch_k = min(top_k * 3 if rerank else top_k, len(jobs_list))
    candidates: list[tuple[JobPosting, float]] = embed_and_rank(
        resume_text, jobs_list, top_k=fetch_k
    )

    # Stage 2: optional LLM rerank
    if rerank and candidates:
        match_results: list[MatchResult] = await rerank_with_llm(
            resume_text, candidates[: top_k * 2], tracker
        )
    else:
        match_results = [
            MatchResult(job=j, similarity=s) for j, s in candidates[:top_k]
        ]

    # Build final results and persist
    search_results: list[SearchJobResult] = []
    for match in match_results[:top_k]:
        company = url_to_company.get(match.job.url, "Unknown")
        store.upsert(company, match)
        search_results.append(
            SearchJobResult(
                company=company,
                job=match.job,
                similarity=match.similarity,
                reason=match.reason,
            )
        )

    return SearchResponse(
        companies_searched=len(companies),
        companies_failed=failed,
        failure_reasons=reasons,
        total_jobs_scraped=total_scraped,
        total_jobs_after_filter=len(filtered),
        top_k=top_k,
        results=search_results,
    )

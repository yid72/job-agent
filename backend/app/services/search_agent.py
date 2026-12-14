import asyncio

from app.schemas import JobPosting, MatchResult, SearchJobResult, SearchResponse
from app.services.criteria import load_criteria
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
        store.record_search(company, None if error else len(jobs), error)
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
    per_company = load_criteria().max_per_company

    # Stage 1: embedding rank of everything that passed the filters
    ranked: list[tuple[JobPosting, float]] = embed_and_rank(resume_text, jobs_list, top_k=len(jobs_list))

    # Keep each company's top N, and drop its older suggestions that fell out of that list
    kept: list[tuple[JobPosting, float]] = []
    count: dict[str, int] = {}
    for job, score in ranked:
        company = url_to_company[job.url]
        if count.get(company, 0) < per_company:
            count[company] = count.get(company, 0) + 1
            kept.append((job, score))
    for company in jobs_by_company:
        keep_urls = {j.url for j, _ in kept if url_to_company[j.url] == company}
        for job, score in kept:
            if url_to_company[job.url] == company:
                store.upsert(company, MatchResult(job=job, similarity=score))
        store.prune_suggestions(company, keep_urls)

    # Stage 2: optional LLM rerank of the best overall candidates (adds a reason to each)
    if rerank and kept:
        match_results: list[MatchResult] = await rerank_with_llm(resume_text, kept[: top_k * 2], tracker)
        for match in match_results:
            store.upsert(url_to_company[match.job.url], match)
    else:
        match_results = [MatchResult(job=j, similarity=s) for j, s in kept]

    search_results = [
        SearchJobResult(
            company=url_to_company[m.job.url], job=m.job, similarity=m.similarity, reason=m.reason
        )
        for m in match_results[:top_k]
    ]

    return SearchResponse(
        companies_searched=len(companies),
        companies_failed=failed,
        failure_reasons=reasons,
        total_jobs_scraped=total_scraped,
        total_jobs_after_filter=len(filtered),
        top_k=top_k,
        results=search_results,
    )

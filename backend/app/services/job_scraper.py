import asyncio
import html
import json
import re

import httpx
from bs4 import BeautifulSoup

from app.schemas import JobPosting
from app.services.criteria import load_criteria
from app.services.job_details import (
    Salary,
    greenhouse_workplace_hint,
    salary_from_greenhouse,
    salary_from_lever,
    salary_from_text,
    workplace_from,
)

HEADERS = {"User-Agent": "Mozilla/5.0 (job-matcher-agent)"}


def _detect_board(url: str) -> tuple[str, str] | None:
    """Return (board_type, company_slug) for known job boards."""
    if m := re.search(r"greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)", url):
        return "greenhouse", m.group(1)
    if m := re.search(r"jobs\.lever\.co/([\w-]+)", url):
        return "lever", m.group(1)
    if "jobs.apple.com" in url:
        return "apple", "apple"
    return None


def _html_to_text(markup: str) -> str:
    return BeautifulSoup(markup, "html.parser").get_text(" ", strip=True)


def _posting(title, url, location, desc, salary: Salary | None, workplace) -> JobPosting:
    return JobPosting(
        title=title,
        url=url,
        location=location,
        description=desc,
        salary_min=salary.min if salary else None,
        salary_max=salary.max if salary else None,
        salary_currency=salary.currency if salary else None,
        workplace=workplace.type,
        workplace_detail=workplace.detail,
    )


async def _fetch_greenhouse(client: httpx.AsyncClient, slug: str) -> list[JobPosting]:
    api = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true&pay_transparency=true"
    resp = await client.get(api)
    resp.raise_for_status()
    jobs = []
    for j in resp.json().get("jobs", []):
        # Greenhouse returns the content HTML-escaped; unescape before stripping tags.
        desc = _html_to_text(html.unescape(j.get("content", "")))
        location = (j.get("location") or {}).get("name")
        salary = salary_from_greenhouse(j.get("pay_input_ranges")) or salary_from_text(desc)
        workplace = workplace_from(desc, location, greenhouse_workplace_hint(j.get("metadata")))
        jobs.append(_posting(j["title"], j["absolute_url"], location, desc, salary, workplace))
    return jobs


async def _fetch_lever(client: httpx.AsyncClient, slug: str) -> list[JobPosting]:
    api = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    resp = await client.get(api)
    resp.raise_for_status()
    jobs = []
    for j in resp.json():
        parts = [j.get("descriptionPlain") or _html_to_text(j.get("description", ""))]
        for section in j.get("lists") or []:
            parts.append(f"{section.get('text', '')}: {_html_to_text(section.get('content', ''))}")
        parts.append(j.get("additionalPlain") or "")
        desc = "\n".join(p for p in parts if p)
        location = (j.get("categories") or {}).get("location")
        salary = salary_from_lever(j.get("salaryRange")) or salary_from_text(desc)
        workplace = workplace_from(desc, location, j.get("workplaceType"))
        jobs.append(_posting(j.get("text", "Untitled"), j.get("hostedUrl", ""), location, desc, salary, workplace))
    return jobs


class UnsupportedJobSite(Exception):
    """The page has no job postings we can read (e.g. jobs are rendered by JavaScript)."""


# Apple's search page embeds its results as JSON. Search the target metros for engineering roles.
APPLE_LOCATIONS = {"bay_area": "san-francisco-bay-area-SFMETRO", "seattle": "seattle-SEA"}
APPLE_ALL_US = "united-states-USA"
APPLE_QUERIES = ("software engineer", "AI engineer")
APPLE_MAX_PAGES = 10  # 20 results per page, sorted by relevance


async def _apple_page(client: httpx.AsyncClient, query: str, location: str, page: int) -> tuple[list[dict], int]:
    resp = await client.get(
        "https://jobs.apple.com/en-us/search",
        params={"search": query, "location": location, "page": str(page)},
    )
    resp.raise_for_status()
    m = re.search(r"window\.__staticRouterHydrationData\s*=\s*JSON\.parse\((\".*?\")\);", resp.text, re.S)
    if not m:
        raise UnsupportedJobSite("Apple's job search page changed format; no embedded results found.")
    search = json.loads(json.loads(m.group(1)))["loaderData"]["search"]
    return search.get("searchResults") or [], int(search.get("totalRecords") or 0)


async def _fetch_apple(client: httpx.AsyncClient) -> list[JobPosting]:
    async def crawl(query: str, location: str) -> list[dict]:
        results: list[dict] = []
        for page in range(1, APPLE_MAX_PAGES + 1):
            batch, total = await _apple_page(client, query, location, page)
            results += batch
            if not batch or len(results) >= total:
                break
        return results

    regions = load_criteria().regions
    # Metros Apple's search knows by code; any other region (or remote) falls back to all-US.
    locations = {APPLE_LOCATIONS[r] if r in APPLE_LOCATIONS else APPLE_ALL_US for r in regions} or {APPLE_ALL_US}
    batches = await asyncio.gather(*(crawl(q, loc) for q in APPLE_QUERIES for loc in sorted(locations)))
    jobs: dict[str, JobPosting] = {}
    for r in (r for batch in batches for r in batch):
        url = (
            f"https://jobs.apple.com/en-us/details/{r['reqId']}/{r.get('transformedPostingTitle', '')}"
            f"?team={(r.get('team') or {}).get('teamCode', '')}"
        )
        if url in jobs:
            continue
        location = "; ".join(loc.get("name", "") for loc in r.get("locations") or []) or None
        desc = r.get("jobSummary") or ""
        workplace = workplace_from(desc, location, "Remote" if r.get("homeOffice") else None)
        jobs[url] = _posting(r["postingTitle"], url, location, desc, salary_from_text(desc), workplace)
    return list(jobs.values())


# A job link's path has a job-ish segment followed by an id with digits, e.g. /jobs/12345 or /details/200699-3401/...
_JOB_LINK_RE = re.compile(r"/(?:job|jobs|position|positions|opening|openings|details|requisition)s?/[^/?#]*\d{3,}", re.I)


async def _fetch_generic(client: httpx.AsyncClient, url: str) -> list[JobPosting]:
    """Fallback: scrape links that look like individual job postings from an HTML page."""
    resp = await client.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    jobs: list[JobPosting] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href: str = a["href"]
        text = a.get_text(" ", strip=True)
        if not text or len(text) < 5 or href.lower().endswith(".pdf"):
            continue
        if _JOB_LINK_RE.search(href):
            full_url = str(httpx.URL(str(resp.url)).join(href))
            if full_url in seen:
                continue
            seen.add(full_url)
            jobs.append(JobPosting(title=text, url=full_url, description=text))
    if not jobs:
        raise UnsupportedJobSite(
            "No job postings found on this page. It probably loads jobs with JavaScript, "
            "which this scraper can't run. Use the company's Greenhouse or Lever board if it has one."
        )
    return jobs


async def fetch_jobs(job_site_url: str) -> list[JobPosting]:
    """Fetch job postings from a company job site."""
    async with httpx.AsyncClient(
        headers=HEADERS, timeout=30, follow_redirects=True
    ) as client:
        board = _detect_board(job_site_url)
        if board:
            board_type, slug = board
            if board_type == "greenhouse":
                return await _fetch_greenhouse(client, slug)
            if board_type == "lever":
                return await _fetch_lever(client, slug)
            if board_type == "apple":
                return await _fetch_apple(client)
        return await _fetch_generic(client, job_site_url)
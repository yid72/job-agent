import re

import httpx
from bs4 import BeautifulSoup

from app.schemas import JobPosting

HEADERS = {"User-Agent": "Mozilla/5.0 (job-matcher-agent)"}


def _detect_board(url: str) -> tuple[str, str] | None:
    """Return (board_type, company_slug) for known job boards."""
    if m := re.search(r"greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)", url):
        return "greenhouse", m.group(1)
    if m := re.search(r"jobs\.lever\.co/([\w-]+)", url):
        return "lever", m.group(1)
    return None


async def _fetch_greenhouse(client: httpx.AsyncClient, slug: str) -> list[JobPosting]:
    api = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    resp = await client.get(api)
    resp.raise_for_status()
    jobs = []
    for j in resp.json().get("jobs", []):
        desc = BeautifulSoup(j.get("content", ""), "html.parser").get_text(" ", strip=True)
        jobs.append(JobPosting(
            title=j["title"],
            url=j["absolute_url"],
            location=(j.get("location") or {}).get("name"),
            description=desc,
        ))
    return jobs


async def _fetch_lever(client: httpx.AsyncClient, slug: str) -> list[JobPosting]:
    api = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    resp = await client.get(api)
    resp.raise_for_status()
    jobs = []
    for j in resp.json():
        desc = BeautifulSoup(j.get("description", ""), "html.parser").get_text(" ", strip=True)
        jobs.append(JobPosting(
            title=j.get("text", "Untitled"),
            url=j.get("hostedUrl", ""),
            location=(j.get("categories") or {}).get("location"),
            description=desc,
        ))
    return jobs


async def _fetch_generic(client: httpx.AsyncClient, url: str) -> list[JobPosting]:
    """Fallback: scrape links that look like job postings from an HTML page."""
    resp = await client.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    jobs: list[JobPosting] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href: str = a["href"]
        text = a.get_text(" ", strip=True)
        if not text or len(text) < 5:
            continue
        if re.search(r"/(job|jobs|careers|position|opening)s?/", href, re.I):
            full_url = str(httpx.URL(url).join(href))
            if full_url in seen:
                continue
            seen.add(full_url)
            jobs.append(JobPosting(title=text, url=full_url, description=text))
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
        return await _fetch_generic(client, job_site_url)
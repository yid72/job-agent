"""Find the site a company's job links actually point to.

Many companies use Greenhouse/Lever behind the scenes but show the jobs on their own careers
site (e.g. Coinbase -> coinbase.com/careers), so the board URL alone is misleading.
"""

import asyncio
import re
from urllib.parse import urlparse

import httpx

from app.services.job_scraper import HEADERS

_cache: dict[str, str | None] = {}


def _host(url: str | None) -> str | None:
    host = urlparse(url or "").netloc
    return host.removeprefix("www.") or None


async def _resolve(client: httpx.AsyncClient, board_url: str) -> str | None:
    try:
        if m := re.search(r"greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)", board_url):
            resp = await client.get(f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs")
            resp.raise_for_status()
            jobs = resp.json().get("jobs") or []
            return _host(jobs[0]["absolute_url"]) if jobs else None
        if m := re.search(r"jobs\.lever\.co/([\w-]+)", board_url):
            resp = await client.get(f"https://api.lever.co/v0/postings/{m.group(1)}?mode=json&limit=1")
            resp.raise_for_status()
            jobs = resp.json()
            return _host(jobs[0].get("hostedUrl")) if jobs else None
        if m := re.search(r"jobs\.ashbyhq\.com/([\w.-]+)", board_url):
            resp = await client.get(f"https://api.ashbyhq.com/posting-api/job-board/{m.group(1)}")
            resp.raise_for_status()
            jobs = resp.json().get("jobs") or []
            return _host(jobs[0]["jobUrl"]) if jobs else None
        return _host(board_url)
    except (httpx.HTTPError, ValueError, KeyError):
        return None  # unknown; try again next time


async def careers_sites(boards: dict[str, str]) -> dict[str, str | None]:
    """{company: host} for {company: board_url}; None = no postings found. Cached until restart."""
    todo = {name: url for name, url in boards.items() if url not in _cache}
    if todo:
        async with httpx.AsyncClient(headers=HEADERS, timeout=20, follow_redirects=True) as client:
            hosts = await asyncio.gather(*(_resolve(client, u) for u in todo.values()))
        _cache.update(zip(todo.values(), hosts))
    return {name: _cache.get(url) for name, url in boards.items()}

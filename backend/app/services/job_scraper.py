import asyncio
import html
from datetime import datetime, timezone
import json
import re

import httpx
from bs4 import BeautifulSoup

from app.schemas import JobPosting
from app.services.criteria import load_criteria
from app.services.job_filter import title_matcher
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
    if m := re.search(r"jobs\.ashbyhq\.com/([\w.-]+)", url):
        return "ashby", m.group(1)
    if "jobs.apple.com" in url:
        return "apple", "apple"
    if "careers.oracle.com" in url:
        return "oracle", "oracle"
    if "jobs.netflix.com" in url or "explore.jobs.netflix.net" in url:
        return "netflix", "netflix"
    if m := re.search(r"apply\.workable\.com/([\w-]+)", url):
        return "workable", m.group(1)
    if "myworkdayjobs.com" in url:
        return "workday", url
    return None


def _html_to_text(markup: str) -> str:
    return BeautifulSoup(markup, "html.parser").get_text(" ", strip=True)


def _date(value) -> str | None:
    """ISO 'YYYY-MM-DD' from an ISO timestamp/date string or epoch milliseconds."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc).date().isoformat()
    m = re.match(r"\d{4}-\d{2}-\d{2}", str(value))
    return m.group(0) if m else None


def _posting(title, url, location, desc, salary: Salary | None, workplace, posted=None) -> JobPosting:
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
        posted_at=_date(posted),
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
        jobs.append(_posting(j["title"], j["absolute_url"], location, desc, salary, workplace,
                             j.get("first_published") or j.get("updated_at")))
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
        jobs.append(_posting(j.get("text", "Untitled"), j.get("hostedUrl", ""), location, desc, salary, workplace,
                             j.get("createdAt")))
    return jobs


def _ashby_salary(compensation: dict | None) -> Salary | None:
    for c in (compensation or {}).get("summaryComponents") or []:
        if c.get("compensationType") == "Salary" and "YEAR" in (c.get("interval") or "").upper() and c.get("minValue"):
            return Salary(int(c["minValue"]), int(c.get("maxValue") or c["minValue"]), c.get("currencyCode") or "USD")
    return None


async def _fetch_ashby(client: httpx.AsyncClient, slug: str) -> list[JobPosting]:
    resp = await client.get(
        f"https://api.ashbyhq.com/posting-api/job-board/{slug}", params={"includeCompensation": "true"}
    )
    resp.raise_for_status()
    jobs = []
    for j in resp.json().get("jobs", []):
        if j.get("isListed") is False:
            continue
        locations = [j.get("location")] + [s.get("location") for s in j.get("secondaryLocations") or []]
        location = "; ".join(loc for loc in locations if loc) or None
        if j.get("isRemote") and location and "remote" not in location.lower():
            location += " (Remote)"
        desc = j.get("descriptionPlain") or _html_to_text(j.get("descriptionHtml") or "")
        comp = j.get("compensation") or {}
        salary = (
            _ashby_salary(comp)
            or salary_from_text(comp.get("scrapeableCompensationSalarySummary") or "")
            or salary_from_text(desc)
        )
        workplace = workplace_from(desc, location, j.get("workplaceType"))
        jobs.append(_posting(j["title"], j["jobUrl"], location, desc, salary, workplace, j.get("publishedAt")))
    return jobs


# Oracle's careers site is Oracle Cloud Recruiting; its search API is public.
ORACLE_API = "https://eeho.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
ORACLE_SITE = "CX_45001"
ORACLE_US = "300000000149325"  # location facet id for United States
ORACLE_QUERIES = ("software engineer", "software developer", "AI engineer")
ORACLE_PAGE, ORACLE_MAX_PAGES = 200, 3


async def _fetch_oracle(client: httpx.AsyncClient) -> list[JobPosting]:
    async def crawl(query: str) -> list[dict]:
        out: list[dict] = []
        for page in range(ORACLE_MAX_PAGES):
            finder = (
                f"findReqs;siteNumber={ORACLE_SITE},keyword={query},locationId={ORACLE_US},"
                f"limit={ORACLE_PAGE},offset={page * ORACLE_PAGE},sortBy=RELEVANCY"
            )
            resp = await client.get(
                ORACLE_API,
                params={"onlyData": "true", "expand": "requisitionList.secondaryLocations", "finder": finder},
            )
            resp.raise_for_status()
            item = (resp.json().get("items") or [{}])[0]
            batch = item.get("requisitionList") or []
            out += batch
            if len(batch) < ORACLE_PAGE or len(out) >= int(item.get("TotalJobsCount") or 0):
                break
        return out

    jobs: dict[str, JobPosting] = {}
    for r in (r for batch in await asyncio.gather(*(crawl(q) for q in ORACLE_QUERIES)) for r in batch):
        url = f"https://careers.oracle.com/en/sites/jobsearch/job/{r['Id']}"
        if url in jobs:
            continue
        locations = [r.get("PrimaryLocation")] + [s.get("Name") for s in r.get("secondaryLocations") or []]
        location = "; ".join(dict.fromkeys(loc for loc in locations if loc)) or None
        desc = r.get("ShortDescriptionStr") or ""
        workplace = workplace_from(desc, location, r.get("WorkplaceType") or None)
        jobs[url] = _posting(r["Title"], url, location, desc, salary_from_text(desc), workplace, r.get("PostedDate"))
    return list(jobs.values())


# Netflix's careers site (jobs.netflix.com) is backed by Eightfold's public jobs API.
NETFLIX_API = "https://explore.jobs.netflix.net/api/apply/v2/jobs"
NETFLIX_PAGE = 10  # the API returns at most 10 per request
NETFLIX_QUERY = "software engineer"  # ~150 of ~450 roles; the API rate-limits whole-board crawls
NETFLIX_CONCURRENCY = 2
_NETFLIX_WORKPLACE = {"onsite": "Onsite", "remote": "Remote", "hybrid": "Hybrid"}


async def _fetch_netflix(client: httpx.AsyncClient) -> list[JobPosting]:
    async def page(start: int) -> dict:
        params = {"domain": "netflix.com", "query": NETFLIX_QUERY, "start": start, "num": NETFLIX_PAGE}
        for attempt in range(4):
            resp = await client.get(NETFLIX_API, params=params)
            if resp.status_code != 429:
                break
            # Rate limited: wait as told (or back off 2s, 4s, 8s) and try again.
            await asyncio.sleep(float(resp.headers.get("retry-after") or 2 ** (attempt + 1)))
        resp.raise_for_status()
        return resp.json()

    first = await page(0)
    total = int(first.get("count") or 0)
    sem = asyncio.Semaphore(NETFLIX_CONCURRENCY)

    async def limited(start: int) -> dict:
        async with sem:
            return await page(start)

    rest = await asyncio.gather(*(limited(s) for s in range(NETFLIX_PAGE, total, NETFLIX_PAGE)))
    jobs: dict[str, JobPosting] = {}
    for p in (p for batch in [first, *rest] for p in batch.get("positions") or []):
        url = p.get("canonicalPositionUrl") or f"https://explore.jobs.netflix.net/careers/job/{p['id']}"
        if url in jobs:
            continue
        location = "; ".join(p.get("locations") or [p.get("location") or ""]) or None
        desc = _html_to_text(p.get("job_description") or "")
        hint = _NETFLIX_WORKPLACE.get((p.get("work_location_option") or "").lower())
        created = p.get("t_create")  # epoch seconds
        posted = datetime.fromtimestamp(created, tz=timezone.utc).isoformat() if created else None
        jobs[url] = _posting(p["name"], url, location, desc, salary_from_text(desc), workplace_from(desc, location, hint), posted)
    return list(jobs.values())


_WORKABLE_WORKPLACE = {"remote": "Remote", "hybrid": "Hybrid", "on_site": "Onsite", "onsite": "Onsite"}


async def _fetch_workable(client: httpx.AsyncClient, slug: str) -> list[JobPosting]:
    api = f"https://apply.workable.com/api/v3/accounts/{slug}/jobs"
    body: dict = {"query": "", "location": [], "department": [], "worktype": [], "remote": []}
    results: list[dict] = []
    for _ in range(20):  # 10 per page; follow the paging token
        resp = await client.post(api, json=body)
        resp.raise_for_status()
        data = resp.json()
        results += data.get("results") or []
        if not data.get("nextPage"):
            break
        body["token"] = data["nextPage"]
    jobs = []
    for j in results:
        places = []
        for loc in [j.get("location") or {}, *(j.get("locations") or [])]:
            place = ", ".join(p for p in (loc.get("city"), loc.get("region"), loc.get("country")) if p)
            if place and place not in places:
                places.append(place)
        if j.get("remote"):
            country = (j.get("location") or {}).get("country") or ""
            places.insert(0, f"Remote, {country}".rstrip(", "))
        location = "; ".join(places) or None
        url = f"https://apply.workable.com/{slug}/j/{j['shortcode']}/"
        workplace = workplace_from("", location, _WORKABLE_WORKPLACE.get(j.get("workplace") or ""))
        jobs.append(_posting(j["title"], url, location, "", None, workplace, j.get("published")))
    return jobs


# Workday career sites (e.g. Salesforce) expose a JSON search API behind the page.
WORKDAY_QUERY = "software engineer"
WORKDAY_PAGE, WORKDAY_MAX_RESULTS, WORKDAY_CONCURRENCY = 20, 400, 4


def _workday_us_facet(facets: list[dict]) -> tuple[str, str] | None:
    """(facetParameter, value id) for the United States, if the site offers a country filter."""
    stack = list(facets)
    while stack:
        f = stack.pop()
        for v in f.get("values") or []:
            if "facetParameter" in v:  # nested group
                stack.append(v)
            elif v.get("descriptor") in ("United States of America", "United States", "USA"):
                return f["facetParameter"], v["id"]
    return None


async def _fetch_workday(client: httpx.AsyncClient, board_url: str) -> list[JobPosting]:
    m = re.match(r"https?://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)", board_url)
    if not m:
        raise UnsupportedJobSite(f"Unrecognized Workday URL: {board_url}")
    tenant, wd, site = m.groups()
    host = f"https://{tenant}.{wd}.myworkdayjobs.com"
    api = f"{host}/wday/cxs/{tenant}/{site}"

    async def search(offset: int, facets: dict) -> dict:
        body = {"appliedFacets": facets, "limit": WORKDAY_PAGE, "offset": offset, "searchText": WORKDAY_QUERY}
        resp = await client.post(f"{api}/jobs", json=body)
        resp.raise_for_status()
        return resp.json()

    first = await search(0, {})
    us = _workday_us_facet(first.get("facets") or [])
    facets = {us[0]: [us[1]]} if us else {}
    if facets:
        first = await search(0, facets)
    total = min(int(first.get("total") or 0), WORKDAY_MAX_RESULTS)
    pages = [first] + list(await asyncio.gather(*(search(o, facets) for o in range(WORKDAY_PAGE, total, WORKDAY_PAGE))))
    listed = [p for page in pages for p in page.get("jobPostings") or [] if p.get("externalPath")]

    # The list has no locations or details, so only fetch details for titles that can pass the filters.
    matcher = title_matcher(load_criteria())
    listed = [p for p in listed if matcher(p.get("title", ""))]
    sem = asyncio.Semaphore(WORKDAY_CONCURRENCY)

    async def detail(path: str) -> dict | None:
        async with sem:
            resp = await client.get(api + path)
            if resp.status_code != 200:
                return None
            return resp.json().get("jobPostingInfo")

    jobs: dict[str, JobPosting] = {}
    for info in await asyncio.gather(*(detail(p["externalPath"]) for p in listed)):
        if not info:
            continue
        url = info.get("externalUrl") or f"{host}/{site}{info.get('externalPath', '')}"
        if url in jobs:
            continue
        places = [info.get("location"), *(info.get("additionalLocations") or [])]
        location = "; ".join(p for p in places if p) or None
        desc = _html_to_text(info.get("jobDescription") or "")
        workplace = workplace_from(desc, location, info.get("remoteType"))
        jobs[url] = _posting(info["title"], url, location, desc, salary_from_text(desc), workplace, info.get("startDate"))
    return list(jobs.values())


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
        jobs[url] = _posting(
            r["postingTitle"], url, location, desc, salary_from_text(desc), workplace, r.get("postDateInGMT")
        )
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
            if board_type == "ashby":
                return await _fetch_ashby(client, slug)
            if board_type == "apple":
                return await _fetch_apple(client)
            if board_type == "oracle":
                return await _fetch_oracle(client)
            if board_type == "netflix":
                return await _fetch_netflix(client)
            if board_type == "workable":
                return await _fetch_workable(client, slug)
            if board_type == "workday":
                return await _fetch_workday(client, slug)
        return await _fetch_generic(client, job_site_url)
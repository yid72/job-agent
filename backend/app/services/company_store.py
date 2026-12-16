import json
from pathlib import Path

from app.config import settings

# Storage format: { "anthropic": {"url": "https://...", "category": "ai"}, ... }
# Legacy entries (plain string URL) are transparently upgraded on read.

VALID_CATEGORIES = {"ai", "fintech", "other"}


def _load() -> dict[str, dict]:
    if not settings.companies_file.exists():
        return {}
    raw: dict = json.loads(settings.companies_file.read_text())
    # Upgrade legacy string-only entries
    return {
        k: v if isinstance(v, dict) else {"url": v, "category": "other"}
        for k, v in raw.items()
    }


def _save(companies: dict[str, dict]) -> None:
    settings.companies_file.write_text(json.dumps(companies, indent=2))


def list_all() -> dict[str, str]:
    """Return {name: url} for all companies (used by search agent)."""
    return {k: v["url"] for k, v in _load().items()}


def list_all_with_meta() -> dict[str, dict]:
    """Return {name: {url, category}} for all companies."""
    return _load()


def list_by_category(category: str) -> dict[str, str]:
    """Return {name: url} filtered by category."""
    return {k: v["url"] for k, v in _load().items() if v.get("category") == category}


def get_url(name: str) -> str | None:
    entry = _load().get(name.lower())
    return entry["url"] if entry else None


def add(name: str, job_site_url: str, category: str = "other") -> None:
    companies = _load()
    companies[name.lower()] = {"url": job_site_url, "category": category}
    _save(companies)


def update(name: str, new_name: str | None = None, job_site_url: str | None = None,
           category: str | None = None) -> str | None:
    """Change a company's name, URL or category. Returns its (possibly new) key, or None if not found."""
    companies = _load()
    key = name.lower()
    if key not in companies:
        return None
    entry = dict(companies[key])
    if job_site_url is not None:
        entry["url"] = job_site_url
    if category is not None:
        entry["category"] = category
    new_key = new_name.lower() if new_name else key
    # Rebuild to keep the company in its current position when renamed.
    companies = {(new_key if k == key else k): (entry if k == key else v) for k, v in companies.items()}
    _save(companies)
    return new_key


def remove(name: str) -> bool:
    companies = _load()
    key = name.lower()
    if key not in companies:
        return False
    del companies[key]
    _save(companies)
    return True

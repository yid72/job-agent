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


def remove(name: str) -> bool:
    companies = _load()
    key = name.lower()
    if key not in companies:
        return False
    del companies[key]
    _save(companies)
    return True

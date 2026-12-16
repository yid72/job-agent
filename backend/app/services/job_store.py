import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.schemas import JobPosting, MatchResult

# "closed" = no longer on the company's job board (set by searches, hidden by default)
VALID_STATUSES = {"new", "seen", "applied", "dismissed", "closed"}


_EXTRA_COLUMNS = {
    "salary_min": "INTEGER",
    "salary_max": "INTEGER",
    "salary_currency": "TEXT",
    "workplace": "TEXT",
    "workplace_detail": "TEXT",
    "posted_at": "TEXT",
    "source": "TEXT",  # 'search' (default when NULL) or 'agent'
}


def job_id(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _details(result: MatchResult) -> tuple:
    return _details_of(result.job)


def _details_of(j: JobPosting) -> tuple:
    return (j.salary_min, j.salary_max, j.salary_currency, j.workplace, j.workplace_detail, j.posted_at)


class JobStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id       TEXT PRIMARY KEY,
                    company  TEXT NOT NULL,
                    title    TEXT NOT NULL,
                    url      TEXT NOT NULL,
                    location TEXT,
                    similarity REAL,
                    reason   TEXT,
                    status   TEXT NOT NULL DEFAULT 'new',
                    found_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS searches (
                    company      TEXT PRIMARY KEY,
                    searched_at  TEXT NOT NULL,
                    jobs_fetched INTEGER,
                    error        TEXT
                )
            """)
            # Columns added after the first release: add them to existing databases.
            have = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
            for col, sql_type in _EXTRA_COLUMNS.items():
                if col not in have:
                    conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {sql_type}")

    def upsert(self, company: str, result: MatchResult, source: str = "search") -> None:
        jid = job_id(result.job.url)
        with self._conn() as conn:
            existing = conn.execute(
                "SELECT status, found_at FROM jobs WHERE id = ?", (jid,)
            ).fetchone()
            if existing:
                # Refresh score/reason but preserve user-set status and original found_at.
                # A posting that reappears after being closed counts as new again.
                conn.execute(
                    """UPDATE jobs SET similarity = ?, reason = ?,
                           salary_min = ?, salary_max = ?, salary_currency = ?,
                           workplace = ?, workplace_detail = ?, posted_at = ?,
                           status = CASE WHEN status = 'closed' THEN 'new' ELSE status END,
                           source = CASE WHEN ? = 'agent' THEN 'agent' ELSE source END
                       WHERE id = ?""",
                    (result.similarity, result.reason, *_details(result), source, jid),
                )
            else:
                conn.execute(
                    """INSERT INTO jobs
                           (id, company, title, url, location, similarity, reason, status, found_at,
                            salary_min, salary_max, salary_currency, workplace, workplace_detail, posted_at,
                            source)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        jid,
                        company,
                        result.job.title,
                        result.job.url,
                        result.job.location,
                        result.similarity,
                        result.reason,
                        _now(),
                        *_details(result),
                        source,
                    ),
                )

    def all_jobs(self, status: str | None = None, company: str | None = None) -> list[dict]:
        clauses, params = [], []
        if status:
            clauses.append("status = ?")
            params.append(status)
        else:
            clauses.append("status != 'closed'")
        if company:
            clauses.append("company = ?")
            params.append(company.lower())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT * FROM jobs {where} ORDER BY similarity DESC NULLS LAST", params
            ).fetchall()
            return [dict(row) for row in rows]

    def sync_company(self, company: str, live_jobs: list[JobPosting]) -> int:
        """Reconcile stored jobs with a fresh fetch of the company's board.

        Refreshes salary/workplace on every stored job still posted, and closes new/seen jobs
        that are no longer posted (applied/dismissed keep their status). Returns how many closed.
        """
        live = {j.url: j for j in live_jobs}
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, url, status FROM jobs WHERE company = ?", (company.lower(),)
            ).fetchall()
            updates, stale = [], []
            for r in rows:
                if (j := live.get(r["url"])) is not None:
                    updates.append((*_details_of(j), r["id"]))
                elif r["status"] in ("new", "seen"):
                    stale.append((r["id"],))
            conn.executemany(
                """UPDATE jobs SET salary_min = ?, salary_max = ?, salary_currency = ?,
                       workplace = ?, workplace_detail = ?, posted_at = ? WHERE id = ?""",
                updates,
            )
            conn.executemany("UPDATE jobs SET status = 'closed' WHERE id = ?", stale)
            return len(stale)

    def prune_suggestions(self, company: str, keep_urls: set[str]) -> int:
        """Delete this company's untouched search suggestions that are no longer in its top results.

        Keeps anything the user acted on (seen/applied/dismissed) and jobs the agent saved.
        """
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT id, url FROM jobs WHERE company = ? AND status = 'new'
                       AND COALESCE(source, 'search') = 'search'""",
                (company.lower(),),
            ).fetchall()
            drop = [(r["id"],) for r in rows if r["url"] not in keep_urls]
            conn.executemany("DELETE FROM jobs WHERE id = ?", drop)
            return len(drop)

    def record_search(self, company: str, jobs_fetched: int | None, error: str | None = None) -> None:
        """Remember when a company was last searched (successful or not)."""
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO searches (company, searched_at, jobs_fetched, error) VALUES (?, ?, ?, ?)
                   ON CONFLICT(company) DO UPDATE SET
                       searched_at = excluded.searched_at,
                       jobs_fetched = excluded.jobs_fetched,
                       error = excluded.error""",
                (company.lower(), _now(), jobs_fetched, error),
            )

    def last_search(self, company: str) -> dict | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM searches WHERE company = ?", (company.lower(),)).fetchone()
            return dict(row) if row else None

    def rename_company(self, old: str, new: str) -> None:
        """Move a company's saved jobs and search history to its new name."""
        old, new = old.lower(), new.lower()
        if old == new:
            return
        with self._conn() as conn:
            conn.execute("UPDATE jobs SET company = ? WHERE company = ?", (new, old))
            conn.execute("DELETE FROM searches WHERE company = ?", (new,))
            conn.execute("UPDATE searches SET company = ? WHERE company = ?", (new, old))

    def update_status(self, job_id: str, status: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status = ? WHERE id = ?", (status, job_id)
            )
            return cur.rowcount > 0

    def stats(self) -> dict[str, int]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) as cnt FROM jobs GROUP BY status"
            ).fetchall()
            return {row["status"]: row["cnt"] for row in rows}

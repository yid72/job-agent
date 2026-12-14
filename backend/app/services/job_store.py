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
}


def job_id(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _details(result: MatchResult) -> tuple:
    j = result.job
    return (j.salary_min, j.salary_max, j.salary_currency, j.workplace, j.workplace_detail)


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
            # Columns added after the first release: add them to existing databases.
            have = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
            for col, sql_type in _EXTRA_COLUMNS.items():
                if col not in have:
                    conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {sql_type}")

    def upsert(self, company: str, result: MatchResult) -> None:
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
                           workplace = ?, workplace_detail = ?,
                           status = CASE WHEN status = 'closed' THEN 'new' ELSE status END
                       WHERE id = ?""",
                    (result.similarity, result.reason, *_details(result), jid),
                )
            else:
                conn.execute(
                    """INSERT INTO jobs
                           (id, company, title, url, location, similarity, reason, status, found_at,
                            salary_min, salary_max, salary_currency, workplace, workplace_detail)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?, ?, ?, ?)""",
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
                    updates.append((j.salary_min, j.salary_max, j.salary_currency,
                                    j.workplace, j.workplace_detail, r["id"]))
                elif r["status"] in ("new", "seen"):
                    stale.append((r["id"],))
            conn.executemany(
                """UPDATE jobs SET salary_min = ?, salary_max = ?, salary_currency = ?,
                       workplace = ?, workplace_detail = ? WHERE id = ?""",
                updates,
            )
            conn.executemany("UPDATE jobs SET status = 'closed' WHERE id = ?", stale)
            return len(stale)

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

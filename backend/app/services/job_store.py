import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.schemas import MatchResult

VALID_STATUSES = {"new", "seen", "applied", "dismissed"}


def _job_id(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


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

    def upsert(self, company: str, result: MatchResult) -> None:
        job_id = _job_id(result.job.url)
        with self._conn() as conn:
            existing = conn.execute(
                "SELECT status, found_at FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if existing:
                # Refresh score/reason but preserve user-set status and original found_at
                conn.execute(
                    "UPDATE jobs SET similarity = ?, reason = ? WHERE id = ?",
                    (result.similarity, result.reason, job_id),
                )
            else:
                conn.execute(
                    """INSERT INTO jobs
                           (id, company, title, url, location, similarity, reason, status, found_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'new', ?)""",
                    (
                        job_id,
                        company,
                        result.job.title,
                        result.job.url,
                        result.job.location,
                        result.similarity,
                        result.reason,
                        _now(),
                    ),
                )

    def all_jobs(self, status: str | None = None, company: str | None = None) -> list[dict]:
        clauses, params = [], []
        if status:
            clauses.append("status = ?")
            params.append(status)
        if company:
            clauses.append("company = ?")
            params.append(company.lower())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT * FROM jobs {where} ORDER BY similarity DESC NULLS LAST", params
            ).fetchall()
            return [dict(row) for row in rows]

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

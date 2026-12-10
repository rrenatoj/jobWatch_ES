from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from models import Job

SCHEMA_VERSION = 2

TRACKING_PARAMS = {
    "fbclid",
    "gclid",
    "gbraid",
    "wbraid",
    "msclkid",
    "ref",
    "source",
    "src",
    "mc_cid",
    "mc_eid",
    "jobboardsource",
}


class DatabaseError(Exception):
    """Falha de banco que deve interromper o ciclo."""


def normalize_url(url: str) -> str:
    raw = url.strip()
    parts = urlsplit(raw)

    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError(f"URL inválida: {url!r}")

    netloc = parts.netloc.lower()

    path = parts.path
    if path.endswith("/") and path != "/":
        path = path.rstrip("/")

    query_pairs = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_")
        and key.lower() not in TRACKING_PARAMS
    ]
    query_pairs.sort()

    return urlunsplit((scheme, netloc, path, urlencode(query_pairs), ""))


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _migration_1(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            id                      INTEGER PRIMARY KEY,
            title                   TEXT NOT NULL,
            company                 TEXT,
            location                TEXT,
            url                     TEXT NOT NULL,
            url_normalized          TEXT NOT NULL UNIQUE,
            source                  TEXT NOT NULL,
            description             TEXT,
            published_at            TEXT,
            work_mode               TEXT,
            first_seen_at           TEXT NOT NULL,
            last_seen_at            TEXT NOT NULL,
            notification_status     TEXT NOT NULL DEFAULT 'pending'
                                    CHECK (notification_status IN ('pending', 'sent', 'failed')),
            notification_attempts   INTEGER NOT NULL DEFAULT 0,
            last_notification_error TEXT,
            notified_at             TEXT
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_jobs_pending
            ON jobs (first_seen_at)
            WHERE notification_status = 'pending'
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_jobs_first_seen
            ON jobs (first_seen_at DESC)
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_jobs_source
            ON jobs (source)
        """
    )


def _migration_2(connection: sqlite3.Connection) -> None:
    """Estado 'skipped': vaga gravada na primeira carga, sem notificação.

    SQLite não altera CHECK: recria a tabela com os mesmos dados.
    """
    connection.execute(
        """
        CREATE TABLE jobs_v2 (
            id                      INTEGER PRIMARY KEY,
            title                   TEXT NOT NULL,
            company                 TEXT,
            location                TEXT,
            url                     TEXT NOT NULL,
            url_normalized          TEXT NOT NULL UNIQUE,
            source                  TEXT NOT NULL,
            description             TEXT,
            published_at            TEXT,
            work_mode               TEXT,
            first_seen_at           TEXT NOT NULL,
            last_seen_at            TEXT NOT NULL,
            notification_status     TEXT NOT NULL DEFAULT 'pending'
                                    CHECK (notification_status IN
                                        ('pending', 'sent', 'failed', 'skipped')),
            notification_attempts   INTEGER NOT NULL DEFAULT 0,
            last_notification_error TEXT,
            notified_at             TEXT
        )
        """
    )
    connection.execute("INSERT INTO jobs_v2 SELECT * FROM jobs")
    connection.execute("DROP TABLE jobs")
    connection.execute("ALTER TABLE jobs_v2 RENAME TO jobs")
    connection.execute(
        """
        CREATE INDEX idx_jobs_pending
            ON jobs (first_seen_at)
            WHERE notification_status = 'pending'
        """
    )
    connection.execute("CREATE INDEX idx_jobs_first_seen ON jobs (first_seen_at DESC)")
    connection.execute("CREATE INDEX idx_jobs_source ON jobs (source)")


MIGRATIONS = {1: _migration_1, 2: _migration_2}


class Database:
    def __init__(self, path: str | Path = "jobs.db") -> None:
        self.path = Path(path)
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)

        try:
            self.connection = sqlite3.connect(str(self.path))
        except sqlite3.Error as exc:
            raise DatabaseError(f"não foi possível abrir {self.path}: {exc}") from exc

        self.connection.row_factory = sqlite3.Row
        try:
            self._migrate()
        except Exception:
            self.connection.close()
            raise

    def _migrate(self) -> None:
        current = self.connection.execute("PRAGMA user_version").fetchone()[0]
        if current > SCHEMA_VERSION:
            raise DatabaseError(
                f"banco na versão {current}, mas o código suporta até {SCHEMA_VERSION}"
            )
        for version in range(current + 1, SCHEMA_VERSION + 1):
            migration = MIGRATIONS[version]
            with self.connection:
                migration(self.connection)
                self.connection.execute(f"PRAGMA user_version = {version}")

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> Database:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def save_new_jobs(self, jobs: list[Job]) -> list[Job]:
        now = utc_now_iso()
        new_jobs: list[Job] = []

        with self.connection:
            for job in jobs:
                url_normalized = normalize_url(job.url)
                row = self.connection.execute(
                    "SELECT id FROM jobs WHERE url_normalized = ?",
                    (url_normalized,),
                ).fetchone()

                if row is None:
                    cursor = self.connection.execute(
                        """
                        INSERT INTO jobs (
                            title, company, location, url, url_normalized,
                            source, description, published_at, work_mode,
                            first_seen_at, last_seen_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            job.title,
                            job.company,
                            job.location,
                            job.url,
                            url_normalized,
                            job.source,
                            job.description,
                            job.published_at,
                            job.work_mode,
                            now,
                            now,
                        ),
                    )
                    new_jobs.append(replace(job, id=cursor.lastrowid))
                else:
                    self.connection.execute(
                        """
                        UPDATE jobs SET
                            title = ?,
                            company = ?,
                            location = ?,
                            url = ?,
                            description = ?,
                            published_at = ?,
                            work_mode = ?,
                            last_seen_at = ?
                        WHERE id = ?
                        """,
                        (
                            job.title,
                            job.company,
                            job.location,
                            job.url,
                            job.description,
                            job.published_at,
                            job.work_mode,
                            now,
                            row["id"],
                        ),
                    )

        return new_jobs

    def get_pending_notifications(self, limit: int | None = None) -> list[Job]:
        sql = """
            SELECT * FROM jobs
            WHERE notification_status = 'pending'
            ORDER BY first_seen_at ASC, id ASC
        """
        params: tuple[int, ...] = ()
        if limit is not None:
            sql += " LIMIT ?"
            params = (limit,)

        rows = self.connection.execute(sql, params).fetchall()
        return [_row_to_job(row) for row in rows]

    def mark_notifications_sent(self, job_ids: list[int]) -> None:
        if not job_ids:
            return

        now = utc_now_iso()
        with self.connection:
            self.connection.executemany(
                """
                UPDATE jobs SET
                    notification_status = 'sent',
                    notified_at = ?,
                    last_notification_error = NULL
                WHERE id = ?
                """,
                [(now, job_id) for job_id in job_ids],
            )

    def mark_notifications_skipped(self, job_ids: list[int]) -> None:
        """Primeira carga: a vaga fica no banco, mas não será notificada."""
        if not job_ids:
            return

        with self.connection:
            self.connection.executemany(
                """
                UPDATE jobs SET notification_status = 'skipped'
                WHERE id = ? AND notification_status = 'pending'
                """,
                [(job_id,) for job_id in job_ids],
            )

    def record_notification_failure(
        self, job_id: int, error: str, max_attempts: int
    ) -> None:
        row = self.connection.execute(
            "SELECT notification_attempts FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            raise DatabaseError(f"vaga não encontrada: {job_id}")

        attempts = row["notification_attempts"] + 1
        status = "failed" if attempts >= max_attempts else "pending"

        with self.connection:
            self.connection.execute(
                """
                UPDATE jobs SET
                    notification_attempts = ?,
                    last_notification_error = ?,
                    notification_status = ?
                WHERE id = ?
                """,
                (attempts, error, status, job_id),
            )


def _row_to_job(row: sqlite3.Row) -> Job:
    return Job(
        id=row["id"],
        title=row["title"],
        company=row["company"],
        location=row["location"],
        url=row["url"],
        source=row["source"],
        description=row["description"],
        published_at=row["published_at"],
        work_mode=row["work_mode"],
    )

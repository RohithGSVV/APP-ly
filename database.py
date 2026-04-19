"""
database.py — SQLite job queue.
Tracks every job from discovery → filtered → applied / failed / skipped.
"""
import sqlite3
import json
from datetime import datetime
from contextlib import contextmanager
from config import DB_PATH


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS jobs (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            url             TEXT UNIQUE NOT NULL,
            title           TEXT,
            company         TEXT,
            location        TEXT,
            salary_min      INTEGER,
            salary_max      INTEGER,
            source          TEXT,            -- linkedin / indeed / greenhouse / lever
            raw_description TEXT,

            status          TEXT DEFAULT 'new',
            -- statuses: new | approved | applying | applied | failed | skipped | review_needed

            filter_reason   TEXT,            -- why it was skipped/rejected by filter
            apply_notes     TEXT,            -- what happened during application
            error_message   TEXT,

            discovered_at   TEXT DEFAULT (datetime('now')),
            applied_at      TEXT,
            updated_at      TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS daily_stats (
            date            TEXT PRIMARY KEY,
            scraped         INTEGER DEFAULT 0,
            approved        INTEGER DEFAULT 0,
            applied         INTEGER DEFAULT 0,
            failed          INTEGER DEFAULT 0,
            skipped         INTEGER DEFAULT 0
        );

        CREATE INDEX IF NOT EXISTS idx_status ON jobs(status);
        CREATE INDEX IF NOT EXISTS idx_discovered ON jobs(discovered_at);
        """)
    print("[DB] Initialized.")


# ── Job writes ────────────────────────────────────────────────────────────────

def upsert_job(url, title, company, location, salary_min=None, salary_max=None,
               source=None, description=None):
    """Insert a new job. If URL already exists, skip (idempotent)."""
    with get_conn() as conn:
        try:
            conn.execute("""
                INSERT INTO jobs (url, title, company, location, salary_min,
                                  salary_max, source, raw_description)
                VALUES (?,?,?,?,?,?,?,?)
            """, (url, title, company, location, salary_min, salary_max,
                  source, description))
            bump_stat("scraped")
            return True   # new job inserted
        except sqlite3.IntegrityError:
            return False  # already exists


def set_status(job_id, status, notes=None, error=None):
    with get_conn() as conn:
        conn.execute("""
            UPDATE jobs SET status=?, apply_notes=?, error_message=?,
                            updated_at=datetime('now')
            WHERE id=?
        """, (status, notes, error, job_id))
    if status == "applied":
        with get_conn() as conn:
            conn.execute("UPDATE jobs SET applied_at=datetime('now') WHERE id=?",
                         (job_id,))
        bump_stat("applied")
    elif status == "failed":
        bump_stat("failed")
    elif status == "skipped":
        bump_stat("skipped")


def set_filter_result(job_id, approved: bool, reason: str = None):
    status = "approved" if approved else "skipped"
    with get_conn() as conn:
        conn.execute("""
            UPDATE jobs SET status=?, filter_reason=?, updated_at=datetime('now')
            WHERE id=?
        """, (status, reason, job_id))
    if approved:
        bump_stat("approved")
    else:
        bump_stat("skipped")


# ── Job reads ─────────────────────────────────────────────────────────────────

def get_jobs_by_status(status, limit=50):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM jobs WHERE status=? ORDER BY discovered_at ASC LIMIT ?",
            (status, limit)
        ).fetchall()
    return [dict(r) for r in rows]


def get_next_to_apply():
    """Return the oldest approved job, or None."""
    with get_conn() as conn:
        row = conn.execute("""
            SELECT * FROM jobs WHERE status='approved'
            ORDER BY discovered_at ASC LIMIT 1
        """).fetchone()
    return dict(row) if row else None


def applied_today_count():
    with get_conn() as conn:
        row = conn.execute("""
            SELECT COUNT(*) as cnt FROM jobs
            WHERE status='applied' AND DATE(applied_at) = DATE('now')
        """).fetchone()
    return row["cnt"] if row else 0


def url_exists(url):
    with get_conn() as conn:
        row = conn.execute("SELECT 1 FROM jobs WHERE url=?", (url,)).fetchone()
    return row is not None


# ── Stats ─────────────────────────────────────────────────────────────────────

def bump_stat(field):
    today = datetime.now().strftime("%Y-%m-%d")
    with get_conn() as conn:
        conn.execute(f"""
            INSERT INTO daily_stats (date, {field}) VALUES (?, 1)
            ON CONFLICT(date) DO UPDATE SET {field} = {field} + 1
        """, (today,))


def get_stats(days=7):
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT * FROM daily_stats ORDER BY date DESC LIMIT ?
        """, (days,)).fetchall()
    return [dict(r) for r in rows]


def export_to_csv(path="jobs_export.csv"):
    import csv
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM jobs ORDER BY discovered_at DESC").fetchall()
    if not rows:
        return
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows([dict(r) for r in rows])
    print(f"[DB] Exported {len(rows)} jobs to {path}")

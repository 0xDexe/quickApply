import sqlite3
from pathlib import Path
from core.logger import get_logger

DB_PATH = "quickapply.db"
_conn = None
log = get_logger("db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    external_id TEXT UNIQUE,
    platform TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT,
    location TEXT,
    url TEXT UNIQUE,
    description TEXT,
    score REAL DEFAULT 0,
    matched INTEGER DEFAULT 0,
    applied INTEGER DEFAULT 0,
    apply_method TEXT DEFAULT '',
    company_careers_url TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER REFERENCES jobs(id),
    status TEXT DEFAULT 'pending',
    apply_method TEXT DEFAULT '',
    error_message TEXT,
    fields_filled INTEGER DEFAULT 0,
    resume_uploaded INTEGER DEFAULT 0,
    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS field_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint TEXT UNIQUE NOT NULL,
    label TEXT,
    field_name TEXT,
    field_type TEXT,
    mapped_key TEXT NOT NULL,
    mapped_value TEXT,
    source TEXT DEFAULT 'claude',
    hit_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_used TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_field_fingerprint ON field_cache(fingerprint);
CREATE INDEX IF NOT EXISTS idx_jobs_url ON jobs(url);
CREATE INDEX IF NOT EXISTS idx_jobs_applied ON jobs(applied);
CREATE INDEX IF NOT EXISTS idx_jobs_method ON jobs(apply_method);
"""

def get_connection():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.executescript(SCHEMA)
        _migrate()
        log.info(f"Database initialized at {DB_PATH}")
    return _conn

def _migrate():
    cursor = _conn.execute("PRAGMA table_info(jobs)")
    columns = {row[1] for row in cursor.fetchall()}
    if "apply_method" not in columns:
        _conn.execute("ALTER TABLE jobs ADD COLUMN apply_method TEXT DEFAULT ''")
    if "company_careers_url" not in columns:
        _conn.execute("ALTER TABLE jobs ADD COLUMN company_careers_url TEXT DEFAULT ''")
    cursor = _conn.execute("PRAGMA table_info(applications)")
    columns = {row[1] for row in cursor.fetchall()}
    if "apply_method" not in columns:
        _conn.execute("ALTER TABLE applications ADD COLUMN apply_method TEXT DEFAULT ''")
    _conn.commit()

def execute(query, params=None):
    conn = get_connection()
    cursor = conn.execute(query, params or ())
    conn.commit()
    return cursor

def fetch_one(query, params=None):
    conn = get_connection()
    return conn.execute(query, params or ()).fetchone()

def fetch_all(query, params=None):
    conn = get_connection()
    return conn.execute(query, params or ()).fetchall()

def close():
    global _conn
    if _conn:
        _conn.close()
        _conn = None

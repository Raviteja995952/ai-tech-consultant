import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS pages(url TEXT PRIMARY KEY, article_id TEXT, sitemap_pos INTEGER, lastmod TEXT,
  sitemap_status TEXT NOT NULL DEFAULT 'new', crawl_status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
  last_error TEXT, content_hash TEXT, title TEXT, active INTEGER NOT NULL DEFAULT 1, first_seen TEXT, last_seen TEXT,
  fetched_at TEXT, indexed_at TEXT);
CREATE TABLE IF NOT EXISTS articles(url TEXT PRIMARY KEY, title TEXT, lastmod TEXT, content_hash TEXT, text TEXT,
  sections_json TEXT, images_json TEXT, active INTEGER NOT NULL DEFAULT 1, updated_at TEXT);
CREATE TABLE IF NOT EXISTS image_analyses(image_hash TEXT PRIMARY KEY, image_url TEXT, article_url TEXT, status TEXT,
  width INTEGER, height INTEGER, bytes INTEGER, analysis_json TEXT, model TEXT, error TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS chunks(id TEXT PRIMARY KEY, article_url TEXT NOT NULL, title TEXT, section TEXT,
  source_type TEXT NOT NULL, text TEXT NOT NULL, image_refs TEXT, ord INTEGER, active INTEGER NOT NULL DEFAULT 1,
  embedding BLOB, embedding_model TEXT, created_at TEXT);
CREATE INDEX IF NOT EXISTS chunks_article ON chunks(article_url);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(chunk_id UNINDEXED, title, section, text, tokenize='porter unicode61');
CREATE TABLE IF NOT EXISTS ingestion_runs(id INTEGER PRIMARY KEY AUTOINCREMENT, mode TEXT, status TEXT, started_at TEXT,
  finished_at TEXT, stats_json TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS escalations(id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT NOT NULL, source TEXT, reason TEXT,
  context_json TEXT, status TEXT NOT NULL DEFAULT 'open', current_version INTEGER NOT NULL DEFAULT 0, created_at TEXT, resolved_at TEXT);
CREATE TABLE IF NOT EXISTS escalation_answers(id INTEGER PRIMARY KEY AUTOINCREMENT, escalation_id INTEGER, version INTEGER,
  answer TEXT, expert TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS query_log(id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT, question TEXT, mode TEXT, status TEXT,
  latency_ms INTEGER, model TEXT, citations_json TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS llm_calls(id INTEGER PRIMARY KEY AUTOINCREMENT, purpose TEXT, provider TEXT, model TEXT,
  input_tokens INTEGER, output_tokens INTEGER, latency_ms INTEGER, cost_usd REAL, ok INTEGER, error TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""

_lock = threading.RLock()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(SCHEMA)
    return conn


class Tx:
    """Serialized transaction context (one writer at a time)."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        _lock.acquire()
        self.conn.execute("BEGIN IMMEDIATE")
        return self.conn

    def __exit__(self, et, ev, tb):
        try:
            self.conn.execute("ROLLBACK" if et else "COMMIT")
        finally:
            _lock.release()


def log_llm_call(conn, rec: dict):
    with _lock:
        conn.execute("INSERT INTO llm_calls(purpose,provider,model,input_tokens,output_tokens,latency_ms,cost_usd,ok,error,created_at)"
                     " VALUES(?,?,?,?,?,?,?,?,?,?)", (rec["purpose"], rec["provider"], rec["model"], rec["input_tokens"],
                                                       rec["output_tokens"], rec["latency_ms"], rec["cost_usd"], int(rec["ok"]), rec["error"], now()))


def get_meta(conn, key, default=None):
    r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return json.loads(r[0]) if r else default


def set_meta(conn, key, value):
    with _lock:
        conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))

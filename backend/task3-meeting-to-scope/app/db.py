import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, client TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS transcripts(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, meeting_key TEXT, title TEXT,
  meeting_date TEXT, payload TEXT NOT NULL, created_at TEXT);
CREATE TABLE IF NOT EXISTS versions(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, version INTEGER NOT NULL, kind TEXT NOT NULL,
  transcript_id INTEGER, status TEXT NOT NULL, payload TEXT NOT NULL, reviewer TEXT, review_notes TEXT, created_at TEXT, decided_at TEXT,
  UNIQUE(project_id, version));
CREATE TABLE IF NOT EXISTS llm_calls(id INTEGER PRIMARY KEY AUTOINCREMENT, purpose TEXT, provider TEXT, model TEXT, input_tokens INTEGER,
  output_tokens INTEGER, latency_ms INTEGER, cost_usd REAL, ok INTEGER, error TEXT, created_at TEXT);
"""
lock = threading.RLock()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path):
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    return c


def log_llm_call(conn, r):
    with lock:
        conn.execute("INSERT INTO llm_calls(purpose,provider,model,input_tokens,output_tokens,latency_ms,cost_usd,ok,error,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (r["purpose"], r["provider"], r["model"], r["input_tokens"], r["output_tokens"], r["latency_ms"], r["cost_usd"], int(r["ok"]), r["error"], now()))


def loads(s, default=None):
    return json.loads(s) if s else default

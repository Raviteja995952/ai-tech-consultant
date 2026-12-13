"""CLI: python -m ingestion.run --limit 30 [--full]"""
import argparse
import asyncio
import json

from app.ai import LLM
from app.config import db_path
from app.db import connect, log_llm_call
from ingestion.crawler import Crawler

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--full", action="store_true")
    a = ap.parse_args()
    conn = connect(db_path())
    llm = LLM(on_call=lambda r: log_llm_call(conn, r))
    stats = asyncio.run(Crawler(conn, llm).run(limit=a.limit, incremental=not a.full))
    print(json.dumps(stats, indent=2))

"""Polite, resumable async crawler with per-page checkpoints, retries, hashing and failure isolation."""
import asyncio
import json
import os
import random
import time

import httpx

from app import embeddings
from app.config import SITEMAP_URL, USER_AGENT
from app.db import Tx, now
from ingestion.parser import parse_article
from ingestion.sitemap import deactivate_url, fetch_sitemap, parse_sitemap, sync_manifest
from multimodal.vision import analyze_image, describe, is_candidate
from retrieval.chunker import chunk_article
from retrieval.store import Store

MAX_ATTEMPTS = 3


class RateLimiter:
    def __init__(self, min_interval: float):
        self.min_interval, self._last, self._lock = min_interval, 0.0, asyncio.Lock()

    async def wait(self):
        async with self._lock:
            delta = self._last + self.min_interval - time.monotonic()
            if delta > 0:
                await asyncio.sleep(delta)
            self._last = time.monotonic()


class Crawler:
    def __init__(self, conn, llm=None, *, concurrency: int | None = None, delay: float | None = None, vision: bool | None = None,
                 max_images: int | None = None, transport: httpx.AsyncBaseTransport | None = None, sitemap_url: str = SITEMAP_URL):
        self.conn, self.llm, self.store = conn, llm, Store(conn)
        self.concurrency = concurrency or int(os.getenv("CRAWL_CONCURRENCY", "2"))
        self.limiter = RateLimiter(delay if delay is not None else float(os.getenv("CRAWL_DELAY_SECONDS", "0.75")))
        self.vision = vision if vision is not None else os.getenv("VISION_ENABLED", "true").lower() == "true"
        self.max_images = max_images if max_images is not None else int(os.getenv("VISION_MAX_IMAGES_PER_ARTICLE", "4"))
        self.transport, self.sitemap_url = transport, sitemap_url
        self.stats = {}

    def _client(self):
        return httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=True, transport=self.transport, timeout=30)

    async def run(self, limit: int | None = None, incremental: bool = True, run_id: int | None = None) -> dict:
        st = self.stats = {"pages_attempted": 0, "pages_indexed": 0, "pages_unchanged_content": 0, "pages_failed": 0,
                           "pages_gone": 0, "chunks_written": 0, "images_analyzed": 0, "images_cached": 0, "images_skipped": 0,
                           "images_failed": 0, "errors": []}
        async with self._client() as client:
            xml = await fetch_sitemap(client, self.sitemap_url)
            st["manifest"] = sync_manifest(self.conn, parse_sitemap(xml))
            if not incremental:  # full refresh: re-check every active page (content hash avoids needless re-indexing)
                with Tx(self.conn) as c:
                    c.execute("UPDATE pages SET crawl_status='pending', attempts=0 WHERE active=1")
            q = ("SELECT url, lastmod, content_hash FROM pages WHERE active=1 AND (crawl_status='pending' OR "
                 "(crawl_status='failed' AND attempts < ?)) ORDER BY sitemap_pos")
            rows = self.conn.execute(q + (" LIMIT ?" if limit else ""), (MAX_ATTEMPTS, limit) if limit else (MAX_ATTEMPTS,)).fetchall()
            sem = asyncio.Semaphore(self.concurrency)

            async def worker(r):
                async with sem:
                    await self._process(client, r["url"], r["lastmod"], r["content_hash"])
                    if run_id:
                        with Tx(self.conn) as c:
                            c.execute("UPDATE ingestion_runs SET stats_json=? WHERE id=?", (json.dumps(st), run_id))

            await asyncio.gather(*(worker(r) for r in rows))
        st["errors"] = st["errors"][:20]
        return st

    async def _fetch(self, client, url):
        for attempt in range(4):
            await self.limiter.wait()
            try:
                r = await client.get(url)
                if r.status_code in (404, 410):
                    return None
                if r.status_code in (429, 500, 502, 503, 504):
                    raise httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
                r.raise_for_status()
                return r.text
            except httpx.HTTPError:
                if attempt == 3:
                    raise
                await asyncio.sleep((2 ** attempt) + random.random())

    async def _process(self, client, url, lastmod, old_hash):
        st = self.stats
        st["pages_attempted"] += 1
        try:
            html = await self._fetch(client, url)
            if html is None:
                with Tx(self.conn) as c:
                    deactivate_url(c, url)
                    c.execute("UPDATE pages SET crawl_status='gone' WHERE url=?", (url,))
                st["pages_gone"] += 1
                return
            art = parse_article(html, url, lastmod)
            if not art.text.strip():
                raise ValueError("no article content extracted")
            exists = self.conn.execute("SELECT 1 FROM chunks WHERE article_url=? AND active=1 LIMIT 1", (url,)).fetchone()
            if old_hash == art.content_hash and exists:
                with Tx(self.conn) as c:
                    c.execute("UPDATE pages SET crawl_status='done', fetched_at=?, last_error=NULL WHERE url=?", (now(), url))
                st["pages_unchanged_content"] += 1
                return
            notes = await asyncio.to_thread(self._vision, art) if (self.vision and self.llm) else {}
            chunks = chunk_article(art, image_notes=notes)
            vecs, model = await asyncio.to_thread(embeddings.embed, [c.text for c in chunks], "RETRIEVAL_DOCUMENT")
            self.store.ensure_index_model(model)
            with Tx(self.conn) as c:  # atomic per-page checkpoint
                self.store.delete_article_chunks(c, url)
                self.store.write_chunks(c, chunks, vecs, model)
                c.execute("INSERT OR REPLACE INTO articles VALUES(?,?,?,?,?,?,?,1,?)",
                          (url, art.title, lastmod, art.content_hash, art.text,
                           json.dumps([{"heading": s.heading, "level": s.level} for s in art.sections]),
                           json.dumps([{"url": i.url, "alt": i.alt, "section": i.section, "analyzed": i.url in notes} for i in art.images]), now()))
                c.execute("UPDATE pages SET crawl_status='done', content_hash=?, title=?, fetched_at=?, indexed_at=?, last_error=NULL "
                          "WHERE url=?", (art.content_hash, art.title, now(), now(), url))
            st["pages_indexed"] += 1
            st["chunks_written"] += len(chunks)
        except Exception as e:  # failure isolation: record and continue with other pages
            st["pages_failed"] += 1
            st["errors"].append(f"{url}: {e.__class__.__name__}: {str(e)[:150]}")
            with Tx(self.conn) as c:
                c.execute("UPDATE pages SET crawl_status='failed', attempts=attempts+1, last_error=? WHERE url=?", (str(e)[:300], url))

    def _vision(self, art) -> dict:
        notes = {}
        cands = [i for i in art.images if is_candidate(i.url)][: self.max_images]
        with httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True) as hc:
            for im in cands:
                res = analyze_image(self.conn, self.llm, im, art.title, art.url, hc)
                key = {"analyzed": "images_analyzed", "skipped": "images_skipped", "failed": "images_failed"}[res["status"]]
                if res.get("cached") and res["status"] == "analyzed":
                    key = "images_cached"
                self.stats[key] += 1
                if res["status"] == "analyzed" and res["analysis"]:
                    notes[im.url] = describe(res["analysis"])
        return notes

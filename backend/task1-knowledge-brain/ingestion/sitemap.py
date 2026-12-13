"""Sitemap download/parse and persistent manifest tracking (new / updated / unchanged / removed)."""
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import httpx

from app.db import Tx, now

NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
ARTICLE_RE = re.compile(r"/support/solutions/articles/(\d+)")


@dataclass
class SitemapEntry:
    url: str
    lastmod: str | None
    article_id: str


def normalize_url(u: str) -> str:
    u = u.strip().split("#")[0].split("?")[0]
    return u.rstrip("/")


def parse_sitemap(xml_text: str) -> list[SitemapEntry]:
    root = ET.fromstring(xml_text.encode() if isinstance(xml_text, str) else xml_text)
    seen, out = set(), []
    for node in root.findall("sm:url", NS):
        loc = node.findtext("sm:loc", default="", namespaces=NS)
        m = ARTICLE_RE.search(loc or "")
        if not m:
            continue  # folders/categories/home are navigation pages, not help articles
        url = normalize_url(loc)
        if m.group(1) in seen:
            continue
        seen.add(m.group(1))
        out.append(SitemapEntry(url, (node.findtext("sm:lastmod", default=None, namespaces=NS) or None), m.group(1)))
    return out


async def fetch_sitemap(client: httpx.AsyncClient, url: str) -> str:
    for attempt in range(4):
        try:
            r = await client.get(url, timeout=60)
            if r.status_code in (429, 500, 502, 503, 504):
                raise httpx.HTTPStatusError("retryable", request=r.request, response=r)
            r.raise_for_status()
            return r.text
        except (httpx.HTTPError,) as e:
            if attempt == 3:
                raise
            import asyncio
            await asyncio.sleep(2 ** attempt)


def sync_manifest(conn, entries: list[SitemapEntry], *, allow_mass_removal: bool = False) -> dict:
    """Upsert sitemap entries into pages; mark pages missing from the sitemap as removed (soft-deactivate)."""
    counts = {"new": 0, "updated": 0, "unchanged": 0, "removed": 0, "total_in_sitemap": len(entries)}
    ts = now()
    current = {e.url for e in entries}
    with Tx(conn) as c:
        existing = {r["url"]: r for r in c.execute("SELECT url, lastmod, active, crawl_status FROM pages")}
        for pos, e in enumerate(entries):
            row = existing.get(e.url)
            if row is None:
                c.execute("INSERT INTO pages(url,article_id,sitemap_pos,lastmod,sitemap_status,crawl_status,first_seen,last_seen)"
                          " VALUES(?,?,?,?, 'new','pending',?,?)", (e.url, e.article_id, pos, e.lastmod, ts, ts))
                counts["new"] += 1
            elif row["lastmod"] != e.lastmod or not row["active"]:
                c.execute("UPDATE pages SET lastmod=?, sitemap_pos=?, sitemap_status='updated', crawl_status='pending', active=1,"
                          " attempts=0, last_seen=? WHERE url=?", (e.lastmod, pos, ts, e.url))
                counts["updated"] += 1
            else:
                c.execute("UPDATE pages SET sitemap_pos=?, sitemap_status='unchanged', last_seen=? WHERE url=?", (pos, ts, e.url))
                counts["unchanged"] += 1
        missing = [u for u, r in existing.items() if r["active"] and u not in current]
        active_total = sum(1 for r in existing.values() if r["active"])
        # Safety: a truncated/broken sitemap must not wipe the index.
        if missing and (allow_mass_removal or len(missing) <= max(5, active_total * 0.2)):
            for u in missing:
                deactivate_url(c, u)
            counts["removed"] = len(missing)
        elif missing:
            counts["removal_skipped_safety"] = len(missing)
    return counts


def deactivate_url(c, url: str):
    c.execute("UPDATE pages SET sitemap_status='removed', active=0 WHERE url=?", (url,))
    c.execute("UPDATE articles SET active=0 WHERE url=?", (url,))
    ids = [r[0] for r in c.execute("SELECT id FROM chunks WHERE article_url=?", (url,))]
    c.execute("UPDATE chunks SET active=0 WHERE article_url=?", (url,))
    for i in ids:
        c.execute("DELETE FROM chunks_fts WHERE chunk_id=?", (i,))

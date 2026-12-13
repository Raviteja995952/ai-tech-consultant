import asyncio

import httpx

from ingestion.crawler import Crawler
from ingestion.parser import parse_article
from ingestion.sitemap import parse_sitemap, sync_manifest
from retrieval.chunker import chunk_article
from tests.conftest import ARTICLE_HTML, SITEMAP


def test_sitemap_parses_only_articles_and_dedupes():
    entries = parse_sitemap(SITEMAP)
    assert [e.article_id for e in entries] == ["111", "222"]
    assert entries[0].lastmod == "2026-01-01"


def test_manifest_tracks_new_updated_unchanged_removed(conn):
    e = parse_sitemap(SITEMAP)
    assert sync_manifest(conn, e)["new"] == 2
    assert sync_manifest(conn, e)["unchanged"] == 2
    e[0].lastmod = "2026-02-01"
    c = sync_manifest(conn, e)
    assert c["updated"] == 1 and c["unchanged"] == 1
    c = sync_manifest(conn, e[:1])
    assert c["removed"] == 1
    assert conn.execute("SELECT active, sitemap_status FROM pages WHERE url LIKE '%222%'").fetchone()[:] == (0, "removed")


def test_parser_strips_noise_and_keeps_structure():
    a = parse_article(ARTICLE_HTML, "https://support.example.com/support/solutions/articles/111")
    assert a.title == "How Refunds Work"
    assert "Cyber Monday" not in a.text and "Copyright" not in a.text and "Pricing" not in a.text
    assert [s.heading for s in a.sections] == ["How Refunds Work", "Issuing a refund", "Partial refunds"]
    assert "Stripe | Yes" in a.text
    assert a.images[0].url.endswith("refund-screen.png") and a.images[0].section == "Issuing a refund"
    assert len(a.content_hash) == 64


def test_chunker_is_heading_aware_with_overlap_and_image_chunks():
    a = parse_article(ARTICLE_HTML, "https://x/support/solutions/articles/111")
    chunks = chunk_article(a, image_notes={a.images[0].url: "Shows the Refund button"})
    assert {c.section for c in chunks} == {"How Refunds Work", "Issuing a refund", "Partial refunds"}
    assert any(c.source_type == "screenshot" and "Refund button" in c.text for c in chunks)
    long = parse_article("<article class='article-body'>" + "".join(f"<p>{'word ' * 60}{i}</p>" for i in range(10)) + "</article>", "https://x/a/1")
    lc = chunk_article(long, max_chars=700)
    assert len(lc) > 2
    assert lc[0].text.splitlines()[-1] == lc[1].text.splitlines()[2]  # overlap: last block repeated


def _transport(pages, fail_urls=()):
    calls = {"n": 0}

    def handler(req: httpx.Request):
        calls["n"] += 1
        u = str(req.url)
        if u.endswith("sitemap.xml"):
            return httpx.Response(200, text=SITEMAP)
        if any(f in u for f in fail_urls):
            return httpx.Response(500)
        return httpx.Response(200, text=pages.get(u.split("/articles/")[1].split("-")[0], ARTICLE_HTML))
    return httpx.MockTransport(handler), calls


def test_crawler_is_resumable_idempotent_and_isolates_failures(conn):
    t, _ = _transport({}, fail_urls=("222",))
    cr = Crawler(conn, None, delay=0, vision=False, transport=t, sitemap_url="https://support.example.com/sitemap.xml")
    s = asyncio.run(cr.run(limit=None))
    assert s["pages_indexed"] == 1 and s["pages_failed"] == 1   # one failure does not stop the run
    st = dict(conn.execute("SELECT url, crawl_status FROM pages").fetchall())
    assert sorted(st.values()) == ["done", "failed"]
    t2, _ = _transport({})
    cr2 = Crawler(conn, None, delay=0, vision=False, transport=t2, sitemap_url="https://support.example.com/sitemap.xml")
    s2 = asyncio.run(cr2.run(limit=None))   # resume: only the failed page is retried
    assert s2["pages_attempted"] == 1 and s2["pages_indexed"] == 1
    n_chunks = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
    s3 = asyncio.run(Crawler(conn, None, delay=0, vision=False, transport=t2, sitemap_url="https://support.example.com/sitemap.xml").run(incremental=False))
    assert s3["pages_unchanged_content"] == 2 and s3["pages_indexed"] == 0   # same content hash -> no re-index
    assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == n_chunks


def test_crawler_limit(conn):
    t, _ = _transport({})
    s = asyncio.run(Crawler(conn, None, delay=0, vision=False, transport=t, sitemap_url="https://support.example.com/sitemap.xml").run(limit=1))
    assert s["pages_attempted"] == 1
    assert conn.execute("SELECT count(*) FROM pages WHERE crawl_status='pending'").fetchone()[0] == 1

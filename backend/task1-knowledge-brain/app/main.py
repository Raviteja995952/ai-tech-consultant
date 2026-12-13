"""Task 1 - Knowledge Brain API (FastAPI)."""
import asyncio
import json
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app import embeddings
from app.ai import LLM, AINotConfigured, AIError, model_for, resolve_provider
from app.config import SERVICE_DIR, db_path
from app.db import Tx, connect, log_llm_call, now
from app.rag import answer_question, create_escalation
from ingestion.crawler import Crawler
from retrieval.chunker import Chunk
from retrieval.store import Store

state = {"conn": None, "llm": None, "scheduler": None, "run_task": None}


def conn():
    if state["conn"] is None:
        state["conn"] = connect(os.getenv("KB_DB_PATH_OVERRIDE") or db_path())
        state["llm"] = LLM(on_call=lambda r: log_llm_call(state["conn"], r))
    return state["conn"]


async def start_ingestion(limit=None, incremental=True, mode_label="manual") -> int:
    if state["run_task"] and not state["run_task"].done():
        raise HTTPException(409, "An ingestion run is already in progress")
    c = conn()
    with Tx(c) as t:
        run_id = t.execute("INSERT INTO ingestion_runs(mode,status,started_at,stats_json) VALUES(?, 'running', ?, '{}')",
                           (f"{mode_label}:{'incremental' if incremental else 'full'}:limit={limit}", now())).lastrowid

    async def job():
        try:
            stats = await Crawler(c, state["llm"]).run(limit=limit, incremental=incremental, run_id=run_id)
            with Tx(c) as t:
                t.execute("UPDATE ingestion_runs SET status='completed', finished_at=?, stats_json=? WHERE id=?", (now(), json.dumps(stats), run_id))
        except Exception as e:
            with Tx(c) as t:
                t.execute("UPDATE ingestion_runs SET status='failed', finished_at=?, error=? WHERE id=?", (now(), str(e)[:500], run_id))

    state["run_task"] = asyncio.create_task(job())
    return run_id


@asynccontextmanager
async def lifespan(app):
    conn()
    with Tx(state["conn"]) as t:  # runs interrupted by a restart are marked so they can be resumed
        t.execute("UPDATE ingestion_runs SET status='interrupted' WHERE status='running'")
    if os.getenv("ENABLE_SCHEDULER", "false" if os.getenv("VERCEL") else "true").lower() == "true":
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        s = AsyncIOScheduler()
        s.add_job(lambda: asyncio.ensure_future(start_ingestion(int(os.getenv("DAILY_SYNC_LIMIT", "50")), True, "scheduled")),
                  "cron", hour=int(os.getenv("DAILY_SYNC_HOUR", "2")), minute=0, id="daily_sync")
        s.start()
        state["scheduler"] = s
    yield
    if state["scheduler"]:
        state["scheduler"].shutdown(wait=False)


app = FastAPI(title="Knowledge Brain (Task 1)", version="1.0.0", lifespan=lifespan,
              description="Shared knowledge service: crawls Brilliant Directories help articles and answers grounded questions with citations.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def request_id_mw(request: Request, call_next):
    rid = request.headers.get("x-request-id") or str(uuid.uuid4())
    request.state.rid = rid
    resp = await call_next(request)
    resp.headers["x-request-id"] = rid
    return resp


class QueryIn(BaseModel):
    question: str = Field(min_length=3, max_length=4000)
    mode: str = Field("hybrid", pattern="^(hybrid|vector|keyword)$")
    top_k: int = Field(6, ge=1, le=15)
    auto_escalate: bool = True
    source: str = "api"
    model_tier: str = Field("fast", pattern="^(fast|strong)$")
    model: str | None = None


class IngestIn(BaseModel):
    limit: int | None = Field(None, ge=1, le=5000)
    incremental: bool = True
    wait: bool = False


class EscalationIn(BaseModel):
    question: str = Field(min_length=3)
    source: str = "api"
    reason: str = ""
    context: dict = {}


class ResolveIn(BaseModel):
    answer: str = Field(min_length=5)
    expert: str = "support-expert"


@app.post("/query")
def query(body: QueryIn, request: Request):
    try:
        return answer_question(conn(), state["llm"], body.question, mode=body.mode, k=body.top_k, auto_escalate=body.auto_escalate,
                               source=body.source, tier=body.model_tier, model=body.model, request_id=request.state.rid)
    except AINotConfigured as e:
        raise HTTPException(503, str(e))
    except AIError as e:
        raise HTTPException(502, f"AI provider error: {e}")


@app.post("/ingestion/run")
async def ingestion_run(body: IngestIn):
    run_id = await start_ingestion(body.limit, body.incremental)
    if body.wait:
        await state["run_task"]
    return ingestion_status() | {"run_id": run_id}


@app.get("/ingestion/status")
def ingestion_status():
    c = conn()
    pages = {f"{r[0]}": r[1] for r in c.execute("SELECT crawl_status, count(*) FROM pages WHERE active=1 GROUP BY crawl_status")}
    sitemap = {f"{r[0]}": r[1] for r in c.execute("SELECT sitemap_status, count(*) FROM pages GROUP BY sitemap_status")}
    images = {f"{r[0]}": r[1] for r in c.execute("SELECT status, count(*) FROM image_analyses GROUP BY status")}
    runs = [dict(r) | {"stats": json.loads(r["stats_json"] or "{}")} for r in c.execute("SELECT * FROM ingestion_runs ORDER BY id DESC LIMIT 10")]
    for r in runs:
        r.pop("stats_json", None)
    nxt = None
    if state["scheduler"]:
        j = state["scheduler"].get_job("daily_sync")
        nxt = str(j.next_run_time) if j else None
    return {"pages_by_crawl_status": pages, "pages_by_sitemap_status": sitemap, "images": images,
            "articles_indexed": c.execute("SELECT count(*) FROM articles WHERE active=1").fetchone()[0],
            "chunks": {f"{r[0]}": r[1] for r in c.execute("SELECT source_type, count(*) FROM chunks WHERE active=1 GROUP BY source_type")},
            "embedding_model": Store(c).index_model(), "running": bool(state["run_task"] and not state["run_task"].done()),
            "next_scheduled_sync": nxt, "runs": runs}


@app.get("/articles")
def articles(q: str | None = None, limit: int = Query(50, le=500), offset: int = 0):
    c = conn()
    sql = ("SELECT a.url, a.title, a.lastmod, a.updated_at, a.content_hash, length(a.text) AS chars, a.images_json, "
           "(SELECT count(*) FROM chunks ch WHERE ch.article_url=a.url AND ch.active=1) AS chunks FROM articles a WHERE a.active=1")
    args = []
    if q:
        sql += " AND a.title LIKE ?"
        args.append(f"%{q}%")
    rows = c.execute(sql + " ORDER BY a.title LIMIT ? OFFSET ?", (*args, limit, offset)).fetchall()
    total = c.execute("SELECT count(*) FROM articles WHERE active=1").fetchone()[0]
    items = []
    for r in rows:
        d = dict(r)
        imgs = json.loads(d.pop("images_json") or "[]")
        d["images"], d["images_analyzed"] = len(imgs), sum(1 for i in imgs if i.get("analyzed"))
        items.append(d)
    return {"total": total, "items": items}


@app.get("/articles/detail")
def article_detail(url: str):
    c = conn()
    a = c.execute("SELECT * FROM articles WHERE url=?", (url,)).fetchone()
    if not a:
        raise HTTPException(404, "article not found")
    imgs = [dict(r) | {"analysis": json.loads(r["analysis_json"] or "null")} for r in
            c.execute("SELECT image_url,status,width,height,model,error,analysis_json FROM image_analyses WHERE article_url=?", (url,))]
    for i in imgs:
        i.pop("analysis_json", None)
    return {"url": a["url"], "title": a["title"], "text": a["text"], "images": imgs,
            "chunks": [dict(r) for r in c.execute("SELECT id, section, source_type, text FROM chunks WHERE article_url=? AND active=1 ORDER BY ord", (url,))]}


@app.post("/escalations")
def post_escalation(body: EscalationIn):
    eid = create_escalation(conn(), body.question, body.source, body.reason, body.context)
    return get_escalation(eid)


def get_escalation(eid: int):
    c = conn()
    r = c.execute("SELECT * FROM escalations WHERE id=?", (eid,)).fetchone()
    if not r:
        raise HTTPException(404, "escalation not found")
    d = dict(r)
    d["context"] = json.loads(d.pop("context_json") or "{}")
    d["answers"] = [dict(a) for a in c.execute("SELECT version, answer, expert, created_at FROM escalation_answers WHERE escalation_id=? ORDER BY version", (eid,))]
    return d


@app.get("/escalations")
def list_escalations(status: str | None = None):
    c = conn()
    ids = [r[0] for r in (c.execute("SELECT id FROM escalations WHERE status=? ORDER BY id DESC", (status,)) if status
                          else c.execute("SELECT id FROM escalations ORDER BY id DESC"))]
    return {"items": [get_escalation(i) for i in ids[:200]]}


@app.post("/escalations/{eid}/resolve")
def resolve_escalation(eid: int, body: ResolveIn):
    """Stores a versioned expert answer and indexes it so future questions can retrieve it."""
    c = conn()
    esc = get_escalation(eid)
    version = esc["current_version"] + 1
    url = f"escalation://{eid}"
    text = f"Expert answer (verified by {body.expert}) to the question: {esc['question']}\nAnswer: {body.answer}"
    ch = Chunk(f"esc-{eid}-v{version}", url, f"Expert answer #{eid} (v{version})", "Expert answer", "expert_answer", text, [], 0)
    store = Store(c)
    vecs, model = embeddings.embed([text], "RETRIEVAL_DOCUMENT",
                                   backend=("gemini" if (store.index_model() or embeddings.model_name()).startswith("gemini") else "hash"))
    store.ensure_index_model(model)
    with Tx(c) as t:
        t.execute("INSERT INTO escalation_answers(escalation_id,version,answer,expert,created_at) VALUES(?,?,?,?,?)",
                  (eid, version, body.answer, body.expert, now()))
        t.execute("UPDATE escalations SET status='resolved', current_version=?, resolved_at=? WHERE id=?", (version, now(), eid))
        store.delete_article_chunks(t, url)  # previous versions are replaced in the index, kept in escalation_answers
        store.write_chunks(t, [ch], vecs, model)
    return get_escalation(eid)


@app.get("/stats")
def stats():
    c = conn()
    q = {f"{r[0]}": r[1] for r in c.execute("SELECT status, count(*) FROM query_log GROUP BY status")}
    llm = c.execute("SELECT count(*), coalesce(sum(cost_usd),0), coalesce(avg(latency_ms),0), coalesce(sum(1-ok),0) FROM llm_calls").fetchone()
    return {"articles": c.execute("SELECT count(*) FROM articles WHERE active=1").fetchone()[0],
            "chunks": c.execute("SELECT count(*) FROM chunks WHERE active=1").fetchone()[0],
            "screenshots_analyzed": c.execute("SELECT count(*) FROM image_analyses WHERE status='analyzed'").fetchone()[0],
            "pages_in_manifest": c.execute("SELECT count(*) FROM pages WHERE active=1").fetchone()[0],
            "queries": q, "open_escalations": c.execute("SELECT count(*) FROM escalations WHERE status='open'").fetchone()[0],
            "llm_calls": {"count": llm[0], "cost_usd": round(llm[1], 4), "avg_latency_ms": int(llm[2]), "failures": llm[3]},
            "avg_query_latency_ms": int(c.execute("SELECT coalesce(avg(latency_ms),0) FROM query_log").fetchone()[0])}


@app.get("/evals/latest")
def evals_latest():
    p = SERVICE_DIR / "evals" / "results" / "latest.json"
    if not p.exists():
        raise HTTPException(404, "No evaluation results yet. Run: python -m evals.run_evals")
    return json.loads(p.read_text())


@app.get("/health")
def health():
    c = conn()
    provider = resolve_provider()
    return {"status": "ok", "service": "task1-knowledge-brain", "ai_provider": provider,
            "model": model_for("fast") if provider != "none" else None, "embedding_model": Store(c).index_model() or embeddings.model_name(),
            "articles": c.execute("SELECT count(*) FROM articles WHERE active=1").fetchone()[0],
            "chunks": c.execute("SELECT count(*) FROM chunks WHERE active=1").fetchone()[0]}

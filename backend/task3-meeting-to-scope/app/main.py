"""Task 3 - Meeting to Scope API."""
import json
import os

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app import pipeline
from app.ai import LLM, AIError, AINotConfigured, model_for, resolve_provider
from app.config import SERVICE_DIR, TRANSCRIPTS_DIR, db_path
from app.db import connect, loads, lock, log_llm_call, now
from app.knowledge_client import KnowledgeClient

state = {"conn": None, "llm": None, "kb": None}


def conn():
    if state["conn"] is None:
        state["conn"] = connect(os.getenv("SCOPE_DB_PATH_OVERRIDE") or db_path())
        state["llm"] = state["llm"] or LLM(on_call=lambda r: log_llm_call(state["conn"], r))
        state["kb"] = state["kb"] or KnowledgeClient()
    return state["conn"]


app = FastAPI(title="Meeting to Scope (Task 3)", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class ProjectIn(BaseModel):
    name: str = Field(min_length=2)
    client: str = ""


class Turn(BaseModel):
    timestamp: str
    speaker: str
    text: str


class TranscriptIn(BaseModel):
    sample: str | None = None
    title: str | None = None
    meeting_date: str | None = None
    turns: list[Turn] | None = None


class AnalyzeIn(BaseModel):
    transcript_id: int
    model_tier: str = Field("fast", pattern="^(fast|strong)$")
    hourly_rate: float | None = None


class ApproveIn(BaseModel):
    version: int
    reviewer: str = Field(min_length=2)
    decision: str = Field("approve", pattern="^(approve|reject)$")
    notes: str = ""


def _project(pid):
    p = conn().execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    if not p:
        raise HTTPException(404, "project not found")
    return dict(p)


def _versions(pid):
    return [dict(v) | {"payload": loads(v["payload"])} for v in conn().execute("SELECT * FROM versions WHERE project_id=? ORDER BY version", (pid,))]


def _save_version(pid, kind, tid, payload):
    with lock:
        n = conn().execute("SELECT coalesce(max(version),0)+1 FROM versions WHERE project_id=?", (pid,)).fetchone()[0]
        payload["version"] = n
        conn().execute("INSERT INTO versions(project_id,version,kind,transcript_id,status,payload,created_at) VALUES(?,?,?,?, 'draft', ?, ?)",
                       (pid, n, kind, tid, json.dumps(payload), now()))
    return next(v for v in _versions(pid) if v["version"] == n)


def _transcript(pid, tid):
    t = conn().execute("SELECT * FROM transcripts WHERE id=? AND project_id=?", (tid, pid)).fetchone()
    if not t:
        raise HTTPException(404, "transcript not found for this project")
    return loads(t["payload"])


def _run(fn):
    try:
        return fn()
    except AINotConfigured as e:
        raise HTTPException(503, str(e))
    except AIError as e:
        raise HTTPException(502, f"AI provider error: {e}")


@app.get("/transcripts/samples")
def samples():
    return {"items": [json.loads(p.read_text()) for p in sorted(TRANSCRIPTS_DIR.glob("*.json"))]}


@app.get("/projects")
def list_projects():
    out = []
    for p in conn().execute("SELECT * FROM projects ORDER BY id DESC"):
        vs = _versions(p["id"])
        out.append(dict(p) | {"versions": len(vs), "latest_status": vs[-1]["status"] if vs else None,
                              "approved_version": max([v["version"] for v in vs if v["status"] == "approved"], default=None),
                              "transcripts": [dict(t) for t in conn().execute("SELECT id, meeting_key, title, meeting_date FROM transcripts WHERE project_id=?", (p["id"],))]})
    return {"items": out}


@app.post("/projects")
def create_project(body: ProjectIn):
    with lock:
        pid = conn().execute("INSERT INTO projects(name,client,created_at) VALUES(?,?,?)", (body.name, body.client, now())).lastrowid
    return _project(pid)


@app.get("/projects/{pid}")
def get_project(pid: int):
    return _project(pid) | {"versions": _versions(pid)}


@app.post("/projects/{pid}/transcripts")
def add_transcript(pid: int, body: TranscriptIn):
    _project(pid)
    if body.sample:
        p = TRANSCRIPTS_DIR / f"{body.sample}.json"
        if not p.exists():
            raise HTTPException(404, "sample transcript not found")
        payload = json.loads(p.read_text())
    elif body.turns:
        payload = {"key": f"upload-{now()}", "title": body.title or "Uploaded meeting", "meeting_date": body.meeting_date,
                   "turns": [t.model_dump() for t in body.turns]}
    else:
        raise HTTPException(422, "provide sample or turns")
    with lock:
        tid = conn().execute("INSERT INTO transcripts(project_id,meeting_key,title,meeting_date,payload,created_at) VALUES(?,?,?,?,?,?)",
                             (pid, payload.get("key"), payload.get("title"), payload.get("meeting_date"), json.dumps(payload), now())).lastrowid
    return {"id": tid, "title": payload.get("title"), "turns": len(payload["turns"])}


@app.post("/projects/{pid}/analyze")
def analyze(pid: int, body: AnalyzeIn):
    proj, tr = _project(pid), _transcript(pid, body.transcript_id)
    payload = _run(lambda: pipeline.run_baseline(state["llm"], state["kb"], proj, tr, tier=body.model_tier, rate=body.hourly_rate))
    return _save_version(pid, "baseline", body.transcript_id, payload)


@app.post("/projects/{pid}/followup")
def followup(pid: int, body: AnalyzeIn):
    proj, tr = _project(pid), _transcript(pid, body.transcript_id)
    approved = [v for v in _versions(pid) if v["status"] == "approved"]
    if not approved:
        raise HTTPException(409, "No approved baseline: approve a scope before comparing follow-up meetings")
    base = approved[-1]
    payload = _run(lambda: pipeline.run_followup(state["llm"], state["kb"], proj, tr, base["payload"] | {"version": base["version"]},
                                                 tier=body.model_tier, rate=body.hourly_rate))
    return _save_version(pid, "change", body.transcript_id, payload)


@app.post("/projects/{pid}/approve")
def approve(pid: int, body: ApproveIn):
    v = next((x for x in _versions(pid) if x["version"] == body.version), None)
    if not v:
        raise HTTPException(404, "version not found")
    if v["status"] != "draft":
        raise HTTPException(409, f"version is {v['status']}; only drafts can be reviewed")
    issues = (v["payload"].get("proposal") or {}).get("consistency_issues") or []
    status = "approved" if body.decision == "approve" else "rejected"
    with lock:
        if status == "approved":
            conn().execute("UPDATE versions SET status='superseded' WHERE project_id=? AND status='approved'", (pid,))
        conn().execute("UPDATE versions SET status=?, reviewer=?, review_notes=?, decided_at=? WHERE project_id=? AND version=?",
                       (status, body.reviewer, body.notes, now(), pid, body.version))
    return {"version": body.version, "status": status, "reviewer": body.reviewer, "consistency_issues_at_review": issues}


@app.get("/projects/{pid}/versions")
def versions(pid: int):
    _project(pid)
    return {"items": _versions(pid)}


@app.get("/stats")
def stats():
    c = conn()
    v = {r[0]: r[1] for r in c.execute("SELECT status, count(*) FROM versions GROUP BY status")}
    llm = c.execute("SELECT count(*), coalesce(sum(cost_usd),0), coalesce(avg(latency_ms),0), coalesce(sum(1-ok),0) FROM llm_calls").fetchone()
    return {"projects": c.execute("SELECT count(*) FROM projects").fetchone()[0], "transcripts": c.execute("SELECT count(*) FROM transcripts").fetchone()[0],
            "versions_by_status": v, "llm_calls": {"count": llm[0], "cost_usd": round(llm[1], 4), "avg_latency_ms": int(llm[2]), "failures": llm[3]}}


@app.get("/evals/latest")
def evals_latest():
    p = SERVICE_DIR / "evals" / "results" / "latest.json"
    if not p.exists():
        raise HTTPException(404, "No evaluation results yet")
    return json.loads(p.read_text())


@app.get("/health")
def health():
    conn()
    p = resolve_provider()
    return {"status": "ok", "service": "task3-meeting-to-scope", "ai_provider": p, "model": model_for("fast") if p != "none" else None,
            "task1": state["kb"].health()}

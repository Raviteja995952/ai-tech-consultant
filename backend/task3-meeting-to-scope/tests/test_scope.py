import json

import httpx
import pytest
from fastapi.testclient import TestClient

from agents import feasibility_agent, transcript_analyst
from app.ai import LLMResult
from app.config import TRANSCRIPTS_DIR
from app.knowledge_client import KnowledgeClient
from scope_diff import differ

A = json.loads((TRANSCRIPTS_DIR / "meeting_a_website.json").read_text())
C = json.loads((TRANSCRIPTS_DIR / "meeting_c_followup.json").read_text())


class FakeLLM:
    def __init__(self):
        self.purposes = []

    def generate_json(self, system, prompt, purpose="", **kw):
        self.purposes.append(purpose)
        follow = "FOLLOW-UP" in prompt
        if purpose == "analyst_extract":
            if follow:
                items = [{"description": "Booking calendar with Google Calendar sync", "change_type": "added", "baseline_ref": None, "timestamp": "00:00:20", "speaker": "Daniel"},
                         {"description": "Mailchimp integration", "change_type": "removed", "baseline_ref": "REQ-003"},
                         {"description": "Premium plan 99 USD with Verified badge", "change_type": "modified", "baseline_ref": "REQ-002"},
                         {"description": "Keep search", "change_type": "reaffirmed", "baseline_ref": "REQ-001"}]
                return LLMResult({"items": items, "target_delivery_date": "2027-04-10"}, "", "f", "f", 1, 1, 1, 1, 0)
            return LLMResult({"items": [{"description": "Keyword search with distance sorting", "speaker": "Daniel", "timestamp": "00:01:15"},
                                        {"description": "Three membership plans via Stripe"}, {"description": "Mailchimp sync"}],
                              "target_delivery_date": "2027-03-15"}, "", "f", "f", 1, 1, 1, 1, 0)
        if purpose == "analyst_merge":
            return LLMResult({"requirements": json.loads(prompt.split("<extractions>")[1].split("</extractions>")[0])[0]["items"],
                              "target_delivery_date": "2027-04-10" if follow else "2027-03-15"}, "", "f", "f", 1, 1, 1, 1, 0)
        if purpose == "feasibility":
            ids = [i["id"] for i in json.loads(prompt.split("<requirements_with_evidence>")[1].split("</requirements_with_evidence>")[0])]
            return LLMResult({"assessments": [{"id": i, "classification": "existing_configuration", "rationale": "documented"} for i in ids]}, "", "f", "f", 1, 1, 1, 1, 0)
        if purpose == "scope":
            return LLMResult({"objective": "o", "problem": "p", "solution": "s", "deliverables": [{"id": "D1", "title": "Search", "requirement_ids": ["REQ-001"]}]}, "", "f", "f", 1, 1, 1, 1, 0)
        if purpose == "estimation":
            n = 20 if self.purposes.count("estimation") == 1 else 30   # follow-up adds work
            return LLMResult({"tasks": [{"deliverable_id": "D1", "task": "configure", "low": 8, "likely": n, "high": n + 10}]}, "", "f", "f", 1, 1, 1, 1, 0)
        return LLMResult({"title": "Proposal", "executive_summary": "x", "consistency_issues": []}, "", "f", "f", 1, 1, 1, 1, 0)


def kb_transport(status="answered"):
    def h(req):
        return httpx.Response(200, json={"status": status, "answer": "Yes", "citations": [{"url": "https://support/kb/1"}] if status == "answered" else []})
    return httpx.MockTransport(h)


def test_staged_chunking_keeps_whole_turns_with_overlap():
    ch = transcript_analyst.chunk_turns(A["turns"], max_chars=800, overlap=2)
    assert len(ch) > 3
    assert ch[1][:2] == ch[0][-2:]
    assert {t["timestamp"] for c in ch for t in c} == {t["timestamp"] for t in A["turns"]}


def test_analyst_multi_chunk_merge_assigns_ids():
    llm = FakeLLM()
    out = transcript_analyst.analyze(llm, A, max_chars=800)
    assert out["chunks"] > 1 and "analyst_merge" in llm.purposes
    assert [r["id"] for r in out["requirements"]] == ["REQ-001", "REQ-002", "REQ-003"]
    assert out["requirements"][0]["timestamp"] == "00:01:15" and out["requirements"][0]["source_meeting"] == "meeting_a_website"


def test_feasibility_calls_task1_and_downgrades_without_evidence():
    reqs = [{"id": "REQ-001", "description": "search"}]
    calls = []

    def h(req):
        calls.append(json.loads(req.content))
        return httpx.Response(200, json={"status": "insufficient_evidence", "answer": "", "citations": []})
    res = feasibility_agent.assess(FakeLLM(), KnowledgeClient("http://t1", transport=httpx.MockTransport(h)), reqs)
    assert calls and calls[0]["auto_escalate"] is False
    assert res[0]["classification"] == "needs_clarification"   # LLM said existing, but no evidence -> downgraded
    down = KnowledgeClient("http://t1", retries=0, transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    assert feasibility_agent.assess(FakeLLM(), down, reqs)[0]["knowledge_status"] == "unavailable"


def test_baseline_diff_and_out_of_scope():
    base = {"version": 1, "target_delivery_date": "2027-03-15", "requirements": [
        {"id": "REQ-001", "description": "search"}, {"id": "REQ-002", "description": "plans"}, {"id": "REQ-003", "description": "mailchimp"}, {"id": "REQ-004", "description": "blog"}]}
    fu = {"target_delivery_date": "2027-04-10", "requirements": [
        {"description": "booking calendar", "change_type": "added"}, {"description": "drop mailchimp", "change_type": "removed", "baseline_ref": "REQ-003"},
        {"description": "premium 99", "change_type": "modified", "baseline_ref": "REQ-002"}, {"description": "sms alerts", "change_type": "added"}]}
    r = differ.diff(base, fu)
    assert [x["description"] for x in r["added"]] == ["booking calendar", "sms alerts"]
    assert r["removed"][0]["baseline"]["id"] == "REQ-003" and r["modified"][0]["baseline"]["id"] == "REQ-002"
    assert {x["id"] for x in r["unchanged"]} == {"REQ-001", "REQ-004"}
    assert len(r["out_of_scope"]) == 3 and r["timeline"]["delta_days"] == 26
    merged = differ.merge_requirements(base, r)
    assert [m["id"] for m in merged] == ["REQ-001", "REQ-002", "REQ-004", "REQ-005", "REQ-006"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOPE_DB_PATH_OVERRIDE", str(tmp_path / "s.db"))
    from app import main
    main.state.update(conn=None, llm=FakeLLM(), kb=KnowledgeClient("http://t1", transport=kb_transport()))
    return TestClient(main.app)


def test_approval_gate_and_followup_against_approved_baseline(client):
    pid = client.post("/projects", json={"name": "Austin Home Pros", "client": "Daniel"}).json()["id"]
    ta = client.post(f"/projects/{pid}/transcripts", json={"sample": "meeting_a_website"}).json()["id"]
    tc = client.post(f"/projects/{pid}/transcripts", json={"sample": "meeting_c_followup"}).json()["id"]
    v1 = client.post(f"/projects/{pid}/analyze", json={"transcript_id": ta}).json()
    assert v1["status"] == "draft" and v1["payload"]["proposal"]["approval_required"]
    assert v1["payload"]["estimate"]["tasks"][0]["low"] <= v1["payload"]["estimate"]["tasks"][0]["likely"] <= v1["payload"]["estimate"]["tasks"][0]["high"]
    assert v1["payload"]["proposal"]["pricing"]["price_likely"] == 20 * 60
    assert client.post(f"/projects/{pid}/followup", json={"transcript_id": tc}).status_code == 409   # draft is not a baseline
    assert client.post(f"/projects/{pid}/approve", json={"version": 1, "reviewer": "Priya"}).json()["status"] == "approved"
    assert client.post(f"/projects/{pid}/approve", json={"version": 1, "reviewer": "Priya"}).status_code == 409
    v2 = client.post(f"/projects/{pid}/followup", json={"transcript_id": tc}).json()
    cr = v2["payload"]["change_report"]
    assert v2["kind"] == "change" and cr["baseline_version"] == 1
    assert cr["removed"][0]["baseline"]["id"] == "REQ-003" and cr["added"] and cr["out_of_scope"]
    assert cr["estimate_delta_hours"]["likely"] == 10 and cr["timeline"]["delta_days"] == 26
    assert client.get(f"/projects/{pid}/versions").json()["items"][1]["status"] == "draft"
    assert client.get("/stats").json()["projects"] == 1

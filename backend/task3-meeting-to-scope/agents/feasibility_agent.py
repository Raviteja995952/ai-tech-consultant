"""Agent 2 - Product Feasibility: asks Task 1 (HTTP) about each requirement, then classifies."""
import json
import os
import time

from app.knowledge_client import KnowledgeUnavailable

CLASSES = ["existing_configuration", "existing_feature_with_limitations", "potential_custom_development", "needs_clarification"]
SYSTEM = ("You assess whether requirements can be met by Brilliant Directories based ONLY on the knowledge-base evidence given. "
          "If evidence is missing, do not assume the feature exists: use potential_custom_development or needs_clarification.")
PROMPT = """Classify each requirement as one of {classes}.
Return JSON {{"assessments": [{{"id", "classification", "rationale", "evidence_urls": [string]}}]}}
<requirements_with_evidence>
{items}
</requirements_with_evidence>"""


def assess(llm, kb, requirements: list, tier: str = "fast") -> list:
    evidence = {}
    pace = float(os.getenv("FEASIBILITY_PACE_SECONDS", "0"))
    for r in requirements:
        time.sleep(pace)
        try:
            a = kb.query(f"Does Brilliant Directories support this, and how is it configured? {r['description']}")
            evidence[r["id"]] = {"status": a["status"], "answer": a.get("answer", "")[:700],
                                 "urls": [c["url"] for c in a.get("citations", [])]}
        except KnowledgeUnavailable as e:
            evidence[r["id"]] = {"status": "unavailable", "answer": "", "urls": [], "error": str(e)}
    items = [{"id": r["id"], "description": r["description"], "evidence": evidence[r["id"]]} for r in requirements]
    out = llm.generate_json(SYSTEM, PROMPT.format(classes=CLASSES, items=json.dumps(items)), tier=tier, max_tokens=4000, purpose="feasibility").data
    by_id = {a.get("id"): a for a in out.get("assessments", [])}
    result = []
    for r in requirements:
        a, ev = by_id.get(r["id"], {}), evidence[r["id"]]
        cls = a.get("classification") if a.get("classification") in CLASSES else "needs_clarification"
        if ev["status"] == "unavailable":
            cls = "needs_clarification"  # never claim feasibility without Task 1 evidence
        elif cls in ("existing_configuration", "existing_feature_with_limitations") and not ev["urls"]:
            cls = "needs_clarification"
        valid_urls = [u for u in (a.get("evidence_urls") or []) if u in ev["urls"]] or ev["urls"]
        result.append({"id": r["id"], "classification": cls, "rationale": a.get("rationale") or ev.get("error", ""),
                       "knowledge_status": ev["status"], "evidence_urls": valid_urls})
    return result

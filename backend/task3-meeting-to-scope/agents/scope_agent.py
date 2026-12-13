"""Agent 3 - Scope of Work writer (12 required sections)."""
import json

SECTIONS = ["objective", "problem", "agreed_requirements", "solution", "deliverables", "exclusions", "assumptions",
            "dependencies", "acceptance_criteria", "client_responsibilities", "open_questions", "risks"]
SYSTEM = "You write precise Scopes of Work for a web agency. Use only the requirements and feasibility given. No prices."
PROMPT = """Write a Scope of Work. Return JSON with exactly these keys: {keys}.
"objective" and "problem" and "solution" are strings; "deliverables" is a list of {{"id": "D1", "title", "description", "requirement_ids": [..]}};
every other key is a list of strings. Every in-scope requirement must map to a deliverable. Excluded/removed items go in exclusions.
<context>
{ctx}
</context>"""


def write_scope(llm, project: dict, requirements: list, feasibility: list, extra: dict, tier: str = "fast") -> dict:
    ctx = json.dumps({"project": project, "requirements": requirements, "feasibility": feasibility, "meeting": extra})
    d = llm.generate_json(SYSTEM, PROMPT.format(keys=SECTIONS, ctx=ctx), tier=tier, max_tokens=5000, purpose="scope").data
    for k in SECTIONS:
        d.setdefault(k, [] if k not in ("objective", "problem", "solution") else "")
    return {k: d[k] for k in SECTIONS}

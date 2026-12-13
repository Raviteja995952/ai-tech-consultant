"""Agent 4 - Estimation: engineering tasks with Low/Likely/High hours; totals are computed in code."""
import json

SYSTEM = ("You are a senior engineer estimating Brilliant Directories projects. Configuration of native features is cheap; "
          "custom development is expensive and uncertain. Be realistic.")
PROMPT = """Break each deliverable into engineering tasks with hour estimates.
Return JSON {{"tasks": [{{"deliverable_id", "task", "low", "likely", "high", "reasoning", "assumptions": [..], "dependencies": [..],
 "uncertainty": "low|medium|high"}}]}}
<scope>
{scope}
</scope>
<feasibility>
{feas}
</feasibility>"""


def estimate(llm, scope: dict, feasibility: list, tier: str = "fast") -> dict:
    d = llm.generate_json(SYSTEM, PROMPT.format(scope=json.dumps(scope["deliverables"]), feas=json.dumps(feasibility)),
                          tier=tier, max_tokens=5000, purpose="estimation").data
    tasks = []
    for t in d.get("tasks", []):
        lo, li, hi = sorted(float(t.get(k) or 0) for k in ("low", "likely", "high"))  # enforce low <= likely <= high
        tasks.append(t | {"low": lo, "likely": li, "high": hi})
    tot = {k: round(sum(t[k] for t in tasks), 1) for k in ("low", "likely", "high")}
    return {"tasks": tasks, "totals": tot}

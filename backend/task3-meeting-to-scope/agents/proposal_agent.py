"""Agent 5 - Proposal & Review: client-ready proposal; pricing computed from estimates; requires human approval."""
import json
import os

SYSTEM = "You write concise, client-ready proposals. Do not invent numbers: use the pricing block exactly."
PROMPT = """Write a proposal. Return JSON {{"title", "executive_summary", "approach", "timeline", "next_steps": [..], "consistency_issues": [..]}}.
In consistency_issues list any mismatch between scope, estimates and pricing (empty if none).
<inputs>
{inputs}
</inputs>"""


def write_proposal(llm, project: dict, scope: dict, estimate: dict, target_date, rate: float | None = None, currency: str | None = None,
                   tier: str = "fast") -> dict:
    rate = float(rate or os.getenv("HOURLY_RATE", "60"))
    currency = currency or os.getenv("CURRENCY", "USD")
    t = estimate["totals"]
    pricing = {"hourly_rate": rate, "currency": currency, "hours": t,
               "price_low": round(t["low"] * rate, 2), "price_likely": round(t["likely"] * rate, 2), "price_high": round(t["high"] * rate, 2)}
    d = llm.generate_json(SYSTEM, PROMPT.format(inputs=json.dumps({"project": project, "objective": scope["objective"],
                          "deliverables": scope["deliverables"], "exclusions": scope["exclusions"], "pricing": pricing, "target_date": target_date})),
                          tier=tier, max_tokens=3000, purpose="proposal").data
    return {**{k: d.get(k) for k in ("title", "executive_summary", "approach", "timeline", "next_steps", "consistency_issues")},
            "pricing": pricing, "target_delivery_date": target_date, "approval_required": True}

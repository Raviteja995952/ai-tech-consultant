"""Orchestrates the 5 agents. Each stage is a separate module with one responsibility."""
from agents import estimation_agent, feasibility_agent, proposal_agent, scope_agent, transcript_analyst
from scope_diff import differ


def run_baseline(llm, kb, project: dict, transcript: dict, tier="fast", max_chars=6000, rate=None) -> dict:
    a = transcript_analyst.analyze(llm, transcript, max_chars=max_chars, tier=tier)
    feas = feasibility_agent.assess(llm, kb, a["requirements"], tier=tier)
    sow = scope_agent.write_scope(llm, project, a["requirements"], feas, {"target_delivery_date": a["target_delivery_date"], "budget": a["budget"]}, tier=tier)
    est = estimation_agent.estimate(llm, sow, feas, tier=tier)
    prop = proposal_agent.write_proposal(llm, project, sow, est, a["target_delivery_date"], rate=rate, tier=tier)
    return {"requirements": a["requirements"], "target_delivery_date": a["target_delivery_date"], "budget": a["budget"],
            "open_questions": a["open_questions"], "transcript_chunks": a["chunks"], "feasibility": feas, "scope": sow,
            "estimate": est, "proposal": prop}


def run_followup(llm, kb, project: dict, transcript: dict, baseline: dict, tier="fast", max_chars=6000, rate=None) -> dict:
    a = transcript_analyst.analyze(llm, transcript, baseline=baseline["requirements"], max_chars=max_chars, tier=tier)
    report = differ.diff(baseline, a)
    reqs = differ.merge_requirements(baseline, report)
    changed = [r for r in reqs if r.get("status") in ("modified", "added_change_request")]
    new_feas = {f["id"]: f for f in feasibility_agent.assess(llm, kb, changed, tier=tier)} if changed else {}
    feas = [new_feas.get(r["id"]) or next((f for f in baseline["feasibility"] if f["id"] == r["id"]), None) for r in reqs]
    feas = [f for f in feas if f]
    target = report["timeline"]["new"]
    sow = scope_agent.write_scope(llm, project, reqs, feas, {"target_delivery_date": target, "change_report": {k: len(report[k]) for k in ("added", "removed", "modified")}}, tier=tier)
    est = estimation_agent.estimate(llm, sow, feas, tier=tier)
    prop = proposal_agent.write_proposal(llm, project, sow, est, target, rate=rate, tier=tier)
    report["estimate_delta_hours"] = differ.estimate_delta(baseline["estimate"], est)
    return {"requirements": reqs, "target_delivery_date": target, "budget": baseline.get("budget"), "open_questions": a["open_questions"],
            "transcript_chunks": a["chunks"], "feasibility": feas, "scope": sow, "estimate": est, "proposal": prop, "change_report": report}

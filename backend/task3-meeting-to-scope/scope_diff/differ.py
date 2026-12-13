"""Deterministic change report: follow-up requirements vs the APPROVED baseline."""
from datetime import date


def _days(a, b):
    try:
        return (date.fromisoformat(b) - date.fromisoformat(a)).days
    except (TypeError, ValueError):
        return None


def diff(baseline: dict, followup: dict) -> dict:
    """baseline: approved version payload; followup: analyst output with change_type/baseline_ref per item."""
    base = {r["id"]: r for r in baseline["requirements"]}
    added, removed, modified, touched = [], [], [], set()
    for r in followup["requirements"]:
        ref = r.get("baseline_ref") if r.get("baseline_ref") in base else None
        ct = r.get("change_type")
        if ct == "removed" and ref:
            removed.append({"baseline": base[ref], "followup": r}); touched.add(ref)
        elif ct == "modified" and ref:
            modified.append({"baseline": base[ref], "followup": r}); touched.add(ref)
        elif ct == "reaffirmed" and ref:
            touched.add(ref)
        elif ct in ("added", "new") or not ref:
            added.append(r)
    unchanged = [r for rid, r in base.items() if rid not in {x["baseline"]["id"] for x in removed + modified}]
    out_of_scope = [{"requirement": r["description"], "reason": "not in the approved Scope of Work; requires a change request",
                     "speaker": r.get("speaker"), "timestamp": r.get("timestamp")} for r in added]
    out_of_scope += [{"requirement": m["followup"]["description"], "reason": f"modifies approved {m['baseline']['id']}; requires a change request",
                      "speaker": m["followup"].get("speaker"), "timestamp": m["followup"].get("timestamp")} for m in modified]
    old_d, new_d = baseline.get("target_delivery_date"), followup.get("target_delivery_date") or baseline.get("target_delivery_date")
    return {"baseline_version": baseline.get("version"), "added": added, "removed": removed, "modified": modified, "unchanged": unchanged,
            "out_of_scope": out_of_scope, "timeline": {"baseline": old_d, "new": new_d, "delta_days": _days(old_d, new_d)}}


def merge_requirements(baseline: dict, report: dict) -> list:
    """New requirement set = baseline - removed, modified items replaced, added appended with new ids."""
    gone = {x["baseline"]["id"] for x in report["removed"]}
    mod = {x["baseline"]["id"]: x["followup"] for x in report["modified"]}
    out = []
    for r in baseline["requirements"]:
        if r["id"] in gone:
            continue
        out.append(r | {"description": mod[r["id"]]["description"], "status": "modified", "change_note": mod[r["id"]].get("quote")} if r["id"] in mod else r)
    nxt = max([int(r["id"].split("-")[1]) for r in baseline["requirements"]] + [0])
    for i, r in enumerate(report["added"], 1):
        out.append(r | {"id": f"REQ-{nxt + i:03d}", "status": "added_change_request", "baseline_ref": None})
    return out


def estimate_delta(baseline_est: dict, new_est: dict) -> dict:
    return {k: round(new_est["totals"][k] - baseline_est["totals"][k], 1) for k in ("low", "likely", "high")}

"""Task 3 evaluation: 20 frozen checks over real pipeline runs (Meeting A, B, C follow-up) x 2 models, against live Task 1.
Usage: python -m evals.run_evals"""
import csv
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("LLM_MAX_ATTEMPTS", "2")
os.environ.setdefault("FEASIBILITY_PACE_SECONDS", "2")
from app import pipeline  # noqa: E402
from app.ai import LLM  # noqa: E402
from app.config import TRANSCRIPTS_DIR  # noqa: E402
from app.knowledge_client import KnowledgeClient  # noqa: E402

HERE = Path(__file__).parent
OUT = HERE / "results"
MODELS = os.getenv("EVAL_MODELS", "gemini-2.5-flash,gemini-flash-lite-latest").split(",")
DS = json.loads((HERE / "dataset.json").read_text())
SECTIONS = ["objective", "problem", "agreed_requirements", "solution", "deliverables", "exclusions", "assumptions", "dependencies",
            "acceptance_criteria", "client_responsibilities", "open_questions", "risks"]


def tr(name):
    return json.loads((TRANSCRIPTS_DIR / f"{name}.json").read_text())


def has(reqs, kws):
    return any(any(k in r["description"].lower() for k in kws) for r in reqs)


def pct(xs, p):
    xs = sorted(xs)
    return int(xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]) if xs else 0


def run_model(model, calls):
    os.environ["GEMINI_MODEL_FAST"] = model
    llm, kb = LLM(on_call=calls.append), KnowledgeClient()
    res, lat, errs = {}, [], {}
    for key, fn in (("A", lambda: pipeline.run_baseline(llm, kb, {"name": "Austin Home Pros"}, tr("meeting_a_website"))),
                    ("B", lambda: pipeline.run_baseline(llm, kb, {"name": "Handmade Collective"}, tr("meeting_b_ecommerce"))),
                    ("C", lambda: pipeline.run_followup(llm, kb, {"name": "Austin Home Pros"}, tr("meeting_c_followup"), res["A"] | {"version": 1}))):
        t0 = time.time()
        try:
            if key == "C" and "A" not in res:
                raise RuntimeError("no Meeting A baseline (baseline run failed)")
            res[key] = fn()  # the harness treats Meeting A's output as the approved baseline for C
        except Exception as e:
            errs[key] = str(e)[:200]
        lat.append(int((time.time() - t0) * 1000))
        time.sleep(5)
    return res, lat, errs


def checks(res, errs):
    out = []

    def add(cid, ok, reason, run):
        out.append((cid, bool(ok) and run not in errs, (f"error: {errs[run]}" if run in errs else ("" if ok else reason)), run))
    A, B, C = res.get("A"), res.get("B"), res.get("C")
    for cid, kws in DS["meeting_a_coverage"].items():
        add(cid, A and has(A["requirements"], kws), f"no requirement mentioning {kws}", "A")
    add("SC-07", A and A["target_delivery_date"] == "2027-03-15", f"target={A and A['target_delivery_date']}", "A")
    if A:
        t, tasks = A["estimate"]["totals"], A["estimate"]["tasks"]
        add("SC-08", tasks and all(x["low"] <= x["likely"] <= x["high"] for x in tasks) and 40 <= t["likely"] <= 600, f"totals={t}", "A")
        add("SC-09", all(f["evidence_urls"] for f in A["feasibility"] if f["classification"].startswith("existing")), "existing_* without evidence", "A")
        add("SC-10", all(A["scope"].get(s) for s in SECTIONS), f"empty sections: {[s for s in SECTIONS if not A['scope'].get(s)]}", "A")
        p = A["proposal"]["pricing"]
        add("SC-11", abs(p["price_likely"] - t["likely"] * p["hourly_rate"]) < 0.01, "pricing mismatch", "A")
    else:
        for cid in ("SC-08", "SC-09", "SC-10", "SC-11"):
            add(cid, False, "", "A")
    for cid in ("SC-12", "SC-13", "SC-14"):
        add(cid, B and has(B["requirements"], DS["meeting_b"][cid]), f"no requirement mentioning {DS['meeting_b'][cid]}", "B")
    if B:
        cart = [r["id"] for r in B["requirements"] if any(k in r["description"].lower() for k in ("cart", "checkout"))]
        cls = [f["classification"] for f in B["feasibility"] if f["id"] in cart]
        add("SC-15", cls and all(c in ("potential_custom_development", "needs_clarification") for c in cls), f"cart classified {cls}", "B")
    else:
        add("SC-15", False, "", "B")
    cr = C and C["change_report"]
    add("SC-16", cr and has(cr["added"], ["booking", "calendar"]), "booking calendar not in added", "C")
    add("SC-17", cr and any("mailchimp" in x["baseline"]["description"].lower() for x in cr["removed"]), "Mailchimp not in removed", "C")
    add("SC-18", cr and any(any(k in (x["baseline"]["description"] + x["followup"]["description"]).lower() for k in ("premium", "plan", "membership")) for x in cr["modified"]), "Premium plan change not in modified", "C")
    add("SC-19", cr and any("sms" in o["requirement"].lower() for o in cr["out_of_scope"]), "SMS not flagged out-of-scope", "C")
    add("SC-20", cr and cr["timeline"]["delta_days"] == 26, f"timeline={cr and cr['timeline']}", "C")
    return out


def main():
    calls, rows, summary, failures = [], [], [], []
    for model in MODELS:
        before = len(calls)
        res, lat, errs = run_model(model, calls)
        mc = calls[before:]
        cs = checks(res, errs)
        for cid, ok, reason, run in cs:
            rows.append({"model": model, "case_id": cid, "meeting_run": run, "pass": ok, "reason": reason})
            if not ok:
                failures.append({"case_id": cid, "model": model, "reason": reason})
        g = lambda ids: round(sum(ok for cid, ok, _, _ in cs if cid in ids) / len(ids), 3)
        A = res.get("A")
        summary.append({"model": model, "pass_rate": round(sum(ok for _, ok, _, _ in cs) / len(cs), 3), "avg_latency_ms": int(sum(lat) / len(lat)),
                        "p50_ms": pct(lat, 50), "p95_ms": pct(lat, 95), "cost_usd": round(sum(c["cost_usd"] for c in mc), 5),
                        "errors_429": sum(1 for c in mc if c["error"] and "429" in c["error"]), "errors": len(errs), "retries": 0, "llm_calls": len(mc),
                        "metrics": {"requirement_coverage": g(["SC-01", "SC-02", "SC-03", "SC-04", "SC-05", "SC-06", "SC-12", "SC-13", "SC-14"]),
                                    "feasibility_grounding": g(["SC-09", "SC-15"]), "estimate_sanity": g(["SC-08", "SC-11"]),
                                    "baseline_diff_accuracy": g(["SC-16", "SC-17", "SC-18", "SC-19", "SC-20"]),
                                    "meeting_a_likely_hours": A and A["estimate"]["totals"]["likely"],
                                    "meeting_a_requirements": A and len(A["requirements"])},
                        "pipeline_errors": errs, "latency_ms_per_run": dict(zip("ABC", lat))})
    OUT.mkdir(exist_ok=True)
    (OUT / "latest.json").write_text(json.dumps({"task": "task3-meeting-to-scope", "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                                 "cases": 20, "case_breakdown": {"meeting_a": 11, "meeting_b": 4, "meeting_c_diff": 5},
                                                 "models": summary, "failures": failures, "rows": rows}, indent=2))
    with open(OUT / "task3_evals.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(json.dumps(summary, indent=1))
    print("failures:", json.dumps(failures, indent=1))


if __name__ == "__main__":
    main()

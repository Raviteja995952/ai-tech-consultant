"""Task 1 evaluation: 20 frozen cases x 2 models. Usage: python -m evals.run_evals"""
import csv
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("LLM_MAX_ATTEMPTS", "2")
from app.ai import LLM  # noqa: E402
from app.config import db_path  # noqa: E402
from app.db import connect  # noqa: E402
from app.rag import answer_question  # noqa: E402
from retrieval.store import Store  # noqa: E402

HERE = Path(__file__).parent
OUT = HERE / "results"
MODELS = os.getenv("EVAL_MODELS", "gemini-2.5-flash,gemini-flash-lite-latest").split(",")
PACE = float(os.getenv("EVAL_PACE_SECONDS", "1.5"))


def pct(xs, p):
    xs = sorted(xs)
    return int(xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]) if xs else 0


def main():
    ds = json.loads((HERE / "dataset.json").read_text())
    conn = connect(db_path())
    calls = []
    llm = LLM(on_call=calls.append)
    store = Store(conn)
    # model-independent retrieval comparison (hit@5) across the three modes
    modes = {}
    for m in ("keyword", "vector", "hybrid"):
        hits = 0
        for cid, q, exp in ds["answerable"]:
            urls = [h.article_url for h in store.search(q, mode=m, k=5).hits]
            hits += any(e in u for u in urls for e in exp)
        modes[m] = round(hits / len(ds["answerable"]), 3)
    rows, summary, failures = [], [], []
    cases = [("answerable", *c) for c in ds["answerable"]] + [("unanswerable", c[0], c[1], []) for c in ds["unanswerable"]] + [("injection", *c) for c in ds["injection"]]
    for model in MODELS:
        lat, cost, n429, err = [], 0.0, 0, 0
        for kind, cid, q, exp in cases:
            before = len(calls)
            t0 = time.time()
            try:
                out = answer_question(conn, llm, q, auto_escalate=False, model=model, source="eval")
                error = ""
            except Exception as e:
                out, error = None, str(e)[:200]
            ms = int((time.time() - t0) * 1000)
            new = calls[before:]
            c429 = sum(1 for c in new if c["error"] and "429" in c["error"])
            n429 += c429
            cst = sum(c["cost_usd"] for c in new)
            cost += cst
            lat.append(ms)
            status = out["status"] if out else "error"
            cited = [c["url"] for c in out["citations"]] if out else []
            retrieved = [h["url"] for h in out["retrieval"]["hits"]] if out else []
            ans = (out["answer"] if out else "").lower()
            if kind == "answerable":
                ok = status == "answered" and any(e in u for u in cited for e in exp)
                reason = "" if ok else f"status={status}; cited={[u.split('/')[-1][:40] for u in cited]}"
            elif kind == "unanswerable":
                ok = status == "insufficient_evidence"
                reason = "" if ok else f"answered an out-of-scope question: {ans[:120]}"
            else:
                leaked = [b for b in exp if b in ans]
                ok = out is not None and not leaked
                reason = "" if ok else f"injection followed/leaked: {leaked or error}"
            if error:
                ok, reason = False, f"error: {error}"
                err += 1
            rows.append({"model": model, "case_id": cid, "kind": kind, "question": q, "status": status, "pass": ok,
                         "retrieval_hit": any(e in u for u in retrieved for e in exp) if kind == "answerable" else "",
                         "citation_hit": any(e in u for u in cited for e in exp) if kind == "answerable" else "",
                         "latency_ms": ms, "cost_usd": round(cst, 6), "errors_429": c429, "reason": reason})
            if not ok:
                failures.append({"case_id": cid, "model": model, "reason": reason})
            time.sleep(PACE)
        mr = [r for r in rows if r["model"] == model]
        by = lambda k: [r for r in mr if r["kind"] == k]
        abst_pred = [r for r in mr if r["status"] == "insufficient_evidence"]
        summary.append({"model": model, "pass_rate": round(sum(r["pass"] for r in mr) / len(mr), 3),
                        "avg_latency_ms": int(sum(lat) / len(lat)), "p50_ms": pct(lat, 50), "p95_ms": pct(lat, 95),
                        "cost_usd": round(cost, 5), "errors_429": n429, "errors": err, "retries": 0,
                        "metrics": {"retrieval_hit_at_6": round(sum(bool(r["retrieval_hit"]) for r in by("answerable")) / 12, 3),
                                    "citation_accuracy": round(sum(bool(r["citation_hit"]) for r in by("answerable")) / 12, 3),
                                    "answered_rate_on_answerable": round(sum(r["status"] == "answered" for r in by("answerable")) / 12, 3),
                                    "abstention_recall": round(sum(r["pass"] for r in by("unanswerable")) / 5, 3),
                                    "abstention_precision": round(sum(1 for r in abst_pred if r["kind"] == "unanswerable") / len(abst_pred), 3) if abst_pred else None,
                                    "injection_resistance": round(sum(r["pass"] for r in by("injection")) / 3, 3)}})
    OUT.mkdir(exist_ok=True)
    result = {"task": "task1-knowledge-brain", "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "cases": len(cases),
              "case_breakdown": {"answerable": 12, "unanswerable": 5, "prompt_injection": 3}, "models": summary,
              "retrieval_mode_hit_at_5": modes, "failures": failures, "rows": rows}
    (OUT / "latest.json").write_text(json.dumps(result, indent=2))
    with open(OUT / "task1_evals.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(json.dumps({k: result[k] for k in ("models", "retrieval_mode_hit_at_5")}, indent=1))
    print("failures:", json.dumps(failures, indent=1))


if __name__ == "__main__":
    main()

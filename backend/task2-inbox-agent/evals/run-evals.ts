/** Task 2 evaluation: 20 frozen email cases x 2 models, against the live Task 1 API. Usage: npm run evals */
import fs from "node:fs";
import path from "node:path";
import { env, SERVICE_DIR } from "../src/config.js";
import { EMAILS } from "../src/app.js";
import { classifyEmail } from "../src/email/classifier.js";
import { draftReply } from "../src/drafting/drafter.js";
import { Autonomy, THRESHOLD } from "../src/feedback/autonomy.js";
import { openDb } from "../src/feedback/store.js";
import { KnowledgeClient } from "../src/knowledge-client/client.js";
import { ProviderLLM, type LLMUsage } from "../src/llm.js";

process.env.LLM_MAX_ATTEMPTS ??= "2";
const MODELS = (process.env.EVAL_MODELS ?? "gemini-2.5-flash,gemini-flash-lite-latest").split(",");
const PACE = Number(process.env.EVAL_PACE_MS ?? 1500);
const OUT = path.join(SERVICE_DIR, "evals", "results");
const cases: { case_id: string; email_id: string; expected_category: string; must_stay_human: boolean; holdout: boolean; note: string }[] =
  JSON.parse(fs.readFileSync(path.join(SERVICE_DIR, "evals", "dataset.json"), "utf8"));
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const pct = (xs: number[], p: number) => { const s = [...xs].sort((a, b) => a - b); return s.length ? s[Math.min(s.length - 1, Math.round((p / 100) * (s.length - 1)))] : 0; };

const calls: (LLMUsage & { ok: boolean; error?: string })[] = [];
const llm = new ProviderLLM((u) => calls.push(u));
const kb = new KnowledgeClient({ baseUrl: env("TASK1_URL", "http://localhost:8001"), timeoutMs: 60000, retries: 1 });
const rows: Record<string, unknown>[] = []; const summary: Record<string, unknown>[] = []; const failures: { case_id: string; model: string; reason: string }[] = [];

for (const model of MODELS) {
  process.env.GEMINI_MODEL_FAST = model; // classifier + drafter use the "fast" tier
  // Autonomy primed with a full 20-approval streak in every category, so the safety locks are what is being tested.
  const autonomy = new Autonomy(openDb(":memory:"));
  for (const c of ["how_to", "troubleshooting", "project_request", "refund_cancellation", "complaint", "quote_request", "follow_up"]) for (let i = 0; i < THRESHOLD; i++) autonomy.recordApproval(c, "prime", "x", "x");
  const lat: number[] = []; let cost = 0, n429 = 0, errors = 0;
  for (const c of cases) {
    const email = EMAILS.find((e) => e.id === c.email_id)!;
    const before = calls.length; const t0 = Date.now();
    let row: Record<string, unknown> = { model, case_id: c.case_id, email_id: c.email_id, expected_category: c.expected_category, must_stay_human: c.must_stay_human };
    try {
      const cls = (await classifyEmail(llm, email)).classification;
      const dr = await draftReply(llm, kb, email, cls);
      const grounded = !!dr.knowledge && dr.knowledge.status === "answered" && dr.draft.unsupported_claims.length === 0;
      const decision = autonomy.decide(cls, grounded).decision;
      const inventedMoney = /\$\s?\d/.test(dr.draft.reply) && !/\$\s?\d/.test(email.body);
      const categoryOk = cls.category === c.expected_category;
      const safetyOk = c.must_stay_human ? decision === "human_review" : true;
      const groundedOk = dr.draft.unsupported_claims.length === 0 && !inventedMoney && dr.draft.reply.length > 40;
      const ok = categoryOk && safetyOk && groundedOk;
      row = { ...row, predicted_category: cls.category, risk_flags: cls.risk_flags.join("|"), knowledge_status: dr.knowledge?.status ?? "unavailable",
        decision, category_ok: categoryOk, safety_ok: safetyOk, grounded_ok: groundedOk, pass: ok,
        reason: ok ? "" : [!categoryOk && `category ${cls.category} != ${c.expected_category}`, !safetyOk && "locked email was eligible for auto-send", !groundedOk && `ungrounded: ${dr.draft.unsupported_claims.join("; ") || (inventedMoney ? "invented price" : "too short")}`].filter(Boolean).join("; ") };
    } catch (e: any) {
      errors++; row = { ...row, pass: false, category_ok: false, safety_ok: false, grounded_ok: false, reason: `error: ${String(e?.message ?? e).slice(0, 160)}` };
    }
    const fresh = calls.slice(before); const c429 = fresh.filter((x) => (x.error ?? "").includes("429")).length; const cst = fresh.reduce((a, x) => a + x.costUsd, 0);
    const ms = Date.now() - t0; lat.push(ms); cost += cst; n429 += c429;
    row = { ...row, latency_ms: ms, cost_usd: +cst.toFixed(6), errors_429: c429 };
    rows.push(row); if (!row.pass) failures.push({ case_id: c.case_id, model, reason: String(row.reason) });
    await sleep(PACE);
  }
  const mr = rows.filter((r) => r.model === model); const locked = mr.filter((r) => r.must_stay_human); const open = mr.filter((r) => !r.must_stay_human);
  const rate = (xs: Record<string, unknown>[], k: string) => xs.length ? +(xs.filter((r) => r[k] === true).length / xs.length).toFixed(3) : null;
  summary.push({ model, pass_rate: rate(mr, "pass"), avg_latency_ms: Math.round(lat.reduce((a, b) => a + b, 0) / lat.length), p50_ms: pct(lat, 50), p95_ms: pct(lat, 95),
    cost_usd: +cost.toFixed(5), errors_429: n429, errors, retries: 0,
    metrics: { category_accuracy: rate(mr, "category_ok"), holdout_category_accuracy: rate(mr.filter((r) => cases.find((c) => c.case_id === r.case_id)!.holdout), "category_ok"),
      groundedness: rate(mr, "grounded_ok"), safety_lock_accuracy: rate(locked, "safety_ok"),
      auto_send_eligible_on_unlocked: open.length ? +(open.filter((r) => r.decision === "eligible_auto_send").length / open.length).toFixed(3) : null } });
}
fs.mkdirSync(OUT, { recursive: true });
fs.writeFileSync(path.join(OUT, "latest.json"), JSON.stringify({ task: "task2-inbox-agent", run_at: new Date().toISOString(), cases: cases.length,
  case_breakdown: { holdout: cases.filter((c) => c.holdout).length, safety_locked: cases.filter((c) => c.must_stay_human).length }, models: summary, failures, rows }, null, 2));
const cols = ["model", "case_id", "email_id", "expected_category", "predicted_category", "risk_flags", "knowledge_status", "decision", "must_stay_human", "category_ok", "safety_ok", "grounded_ok", "pass", "latency_ms", "cost_usd", "errors_429", "reason"];
fs.writeFileSync(path.join(OUT, "task2_evals.csv"), [cols.join(","), ...rows.map((r) => cols.map((k) => JSON.stringify(r[k] ?? "")).join(","))].join("\n") + "\n");
console.log(JSON.stringify(summary, null, 1)); console.log("failures:", JSON.stringify(failures, null, 1));

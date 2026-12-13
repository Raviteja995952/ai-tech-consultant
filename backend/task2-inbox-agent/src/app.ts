import cors from "cors";
import express, { type Request, type Response, type NextFunction } from "express";
import fs from "node:fs";
import path from "node:path";
import { z } from "zod";
import emailsData from "./data/emails.json" with { type: "json" };
import { SERVICE_DIR } from "./config.js";
import { CATEGORIES, CLASSIFIER_PROMPT_VERSION, classifyEmail, type Email } from "./email/classifier.js";
import { DRAFT_PROMPT_VERSION, draftReply } from "./drafting/drafter.js";
import { Autonomy } from "./feedback/autonomy.js";
import { FeedbackStore, type DB } from "./feedback/store.js";
import type { KnowledgeClient } from "./knowledge-client/client.js";
import { AINotConfigured, modelFor, resolveProvider, type LLM } from "./llm.js";

export const EMAILS: Email[] = emailsData as Email[];
export const PROMPT_VERSION = `${CLASSIFIER_PROMPT_VERSION}+${DRAFT_PROMPT_VERSION}`;

const ApproveBody = z.object({ final_reply: z.string().min(1).optional(), reviewer: z.string().default("reviewer"), feedback_reason: z.string().default("") });
const RejectBody = z.object({ reason: z.string().min(3), reviewer: z.string().default("reviewer") });

export function createApp(deps: { db: DB; llm: LLM; kb: KnowledgeClient }) {
  const store = new FeedbackStore(deps.db); const autonomy = new Autonomy(deps.db);
  const app = express();
  app.use(cors()); app.use(express.json({ limit: "1mb" }));
  const wrap = (fn: (req: Request, res: Response) => Promise<unknown> | unknown) => (req: Request, res: Response, next: NextFunction) => Promise.resolve(fn(req, res)).catch(next);
  const findEmail = (id: string) => EMAILS.find((e) => e.id === id);
  const view = (e: Email) => { const d = store.latestForEmail(e.id); return { ...e, draft: d ? draftView(d) : null }; };
  const draftView = (d: any) => ({ ...d, classification: JSON.parse(d.classification_json ?? "null"), knowledge: JSON.parse(d.knowledge_json ?? "null"), sources: JSON.parse(d.sources_json ?? "[]"), usage: JSON.parse(d.usage_json ?? "null"), autonomy: JSON.parse(d.autonomy_decision ?? "null"), classification_json: undefined, knowledge_json: undefined, sources_json: undefined, usage_json: undefined, autonomy_decision: undefined });

  async function process(email: Email, tier: "fast" | "strong" = "fast") {
    const c = await classifyEmail(deps.llm, email, tier);
    const dr = await draftReply(deps.llm, deps.kb, email, c.classification, { tier, feedbackExamples: store.recentFeedback(c.classification.category) });
    const grounded = !!dr.knowledge && dr.knowledge.status === "answered" && dr.draft.unsupported_claims.length === 0;
    const auto = autonomy.decide(c.classification, grounded, `${email.subject}\n${email.body}`);
    const status = dr.knowledgeError ? "pending_review" : auto.decision === "eligible_auto_send" ? "auto_approved" : "pending_review";
    const id = store.insertDraft({ email_id: email.id, prompt_version: PROMPT_VERSION, original_email: JSON.stringify(email), predicted_category: c.classification.category,
      classification_json: JSON.stringify(c.classification), knowledge_json: JSON.stringify(dr.knowledge ? { status: dr.knowledge.status, answer: dr.knowledge.answer, request_id: dr.knowledge.request_id, escalation_id: dr.escalationId } : { status: "unavailable", error: dr.knowledgeError }),
      sources_json: JSON.stringify(dr.knowledge?.citations ?? []), generated_draft: dr.draft.reply, status, model: dr.usage.model,
      usage_json: JSON.stringify({ classify: c.usage, draft: dr.usage, total_cost_usd: +(c.usage.costUsd + dr.usage.costUsd).toFixed(6), total_latency_ms: c.usage.latencyMs + dr.usage.latencyMs }),
      autonomy_decision: JSON.stringify({ ...auto, needs_human_reason: dr.draft.needs_human_reason, unsupported_claims: dr.draft.unsupported_claims }) });
    if (status === "auto_approved") { store.decide(id, { status, final_reply: dr.draft.reply, edited: false, reviewer: "autonomy" }); }
    return draftView(store.get(id));
  }

  app.get("/health", wrap(async (_q, res) => {
    let task1: unknown; try { task1 = await deps.kb.health(); } catch (e: any) { task1 = { status: "unreachable", error: e.message }; }
    const p = resolveProvider();
    res.json({ status: "ok", service: "task2-inbox-agent", ai_provider: p, model: p === "none" ? null : modelFor("fast"), task1 });
  }));
  app.get("/emails", (req, res) => {
    let list = EMAILS.map(view);
    const { category, status, holdout } = req.query as Record<string, string | undefined>;
    if (category) list = list.filter((e) => (e.draft?.predicted_category ?? e.expected_category) === category);
    if (status) list = list.filter((e) => (e.draft?.status ?? "unprocessed") === status);
    if (holdout) list = list.filter((e) => String(!!e.is_holdout) === holdout);
    res.json({ total: list.length, items: list });
  });
  app.get("/emails/:id", (req, res) => { const e = findEmail(String(req.params.id)); if (!e) return res.status(404).json({ error: "email not found" }); res.json(view(e)); });
  app.post("/emails/:id/process", wrap(async (req, res) => {
    const e = findEmail(String(req.params.id)); if (!e) return res.status(404).json({ error: "email not found" });
    res.json(await process(e, req.body?.model_tier === "strong" ? "strong" : "fast"));
  }));
  app.post("/emails/:id/regenerate", wrap(async (req, res) => {
    const e = findEmail(String(req.params.id)); if (!e) return res.status(404).json({ error: "email not found" });
    const prev = store.latestForEmail(e.id);
    if (prev && prev.status === "pending_review") store.decide(prev.id, { status: "superseded", feedback_reason: req.body?.reason ?? "regenerated" });
    res.json(await process(e, req.body?.model_tier === "strong" ? "strong" : "fast"));
  }));
  app.post("/emails/:id/approve", wrap(async (req, res) => {
    const d = store.latestForEmail(String(req.params.id)); if (!d) return res.status(404).json({ error: "no draft for this email; process it first" });
    if (d.status !== "pending_review") return res.status(409).json({ error: `draft is ${d.status}, not pending_review` });
    const b = ApproveBody.parse(req.body ?? {});
    const final = b.final_reply ?? d.generated_draft ?? "";
    const r = autonomy.recordApproval(d.predicted_category ?? "unknown", d.email_id, d.generated_draft ?? "", final);
    store.decide(d.id, { status: "approved", final_reply: final, human_edited_reply: r.unchanged ? null : final, edited: !r.unchanged, feedback_reason: b.feedback_reason, reviewer: b.reviewer });
    res.json({ draft: draftView(store.get(d.id)), autonomy: r, note: "Approved reply recorded in the simulated outbox (no real email is sent)." });
  }));
  app.post("/emails/:id/reject", wrap(async (req, res) => {
    const d = store.latestForEmail(String(req.params.id)); if (!d) return res.status(404).json({ error: "no draft for this email" });
    if (d.status !== "pending_review") return res.status(409).json({ error: `draft is ${d.status}, not pending_review` });
    const b = RejectBody.parse(req.body ?? {});
    autonomy.recordRejection(d.predicted_category ?? "unknown", d.email_id, b.reason);
    store.decide(d.id, { status: "rejected", feedback_reason: b.reason, reviewer: b.reviewer });
    res.json({ draft: draftView(store.get(d.id)) });
  }));
  app.get("/autonomy", (_q, res) => res.json(autonomy.status(CATEGORIES)));
  app.post("/autonomy/toggle", (req, res) => { const on = z.object({ kill_switch: z.boolean(), actor: z.string().default("admin") }).parse(req.body ?? {}); autonomy.setKillSwitch(on.kill_switch, on.actor); res.json(autonomy.status(CATEGORIES)); });
  app.get("/feedback", (_q, res) => res.json({ items: store.list().map(draftView) }));
  app.get("/stats", (_q, res) => {
    const rows = store.list(10000); const latest = new Map<string, any>(); for (const r of [...rows].reverse()) latest.set(r.email_id, r);
    const by = (k: string) => [...latest.values()].reduce((a: Record<string, number>, r: any) => { a[r[k] ?? "none"] = (a[r[k] ?? "none"] ?? 0) + 1; return a; }, {});
    const processed = [...latest.values()];
    const correct = processed.filter((r) => EMAILS.find((e) => e.id === r.email_id)?.expected_category === r.predicted_category).length;
    const llm = deps.db.prepare("SELECT count(*) n, coalesce(sum(cost_usd),0) cost, coalesce(avg(latency_ms),0) lat, coalesce(sum(1-ok),0) fails FROM llm_calls").get() as any;
    res.json({ emails_total: EMAILS.length, processed: processed.length, by_status: by("status"), by_category: by("predicted_category"),
      classification_accuracy_on_processed: processed.length ? +(correct / processed.length).toFixed(3) : null,
      approved_unchanged: rows.filter((r) => r.status === "approved" && r.edited === 0).length, approved_edited: rows.filter((r) => r.status === "approved" && r.edited === 1).length,
      rejected: rows.filter((r) => r.status === "rejected").length, llm_calls: { count: llm.n, cost_usd: +llm.cost.toFixed(4), avg_latency_ms: Math.round(llm.lat), failures: llm.fails } });
  });
  app.get("/evals/latest", (_q, res) => { const p = path.join(SERVICE_DIR, "evals", "results", "latest.json"); if (!fs.existsSync(p)) return res.status(404).json({ error: "No evaluation results yet. Run: npm run evals" }); res.json(JSON.parse(fs.readFileSync(p, "utf8"))); });
  app.use((err: any, _q: Request, res: Response, _n: NextFunction) => {
    if (err instanceof z.ZodError) return res.status(422).json({ error: "validation failed", issues: err.issues });
    if (err instanceof AINotConfigured) return res.status(503).json({ error: err.message });
    res.status(502).json({ error: err?.message ?? "internal error" });
  });
  return { app, store, autonomy };
}

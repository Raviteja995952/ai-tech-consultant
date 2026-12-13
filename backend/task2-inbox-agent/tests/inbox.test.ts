import { describe, expect, it } from "vitest";
import request from "supertest";
import { z } from "zod";
import { createApp, EMAILS } from "../src/app.js";
import { Autonomy, isUnchanged, normalizeReply, THRESHOLD } from "../src/feedback/autonomy.js";
import { openDb } from "../src/feedback/store.js";
import { KnowledgeClient, KnowledgeUnavailableError } from "../src/knowledge-client/client.js";
import type { LLM } from "../src/llm.js";
import { extractJson } from "../src/llm.js";

const kbAnswer = { request_id: "r1", question: "q", status: "answered", answer: "Go to Finance > Invoices.", citations: [{ source_id: "S1", url: "https://support/x", title: "How refunds work", snippet: "..." }], needs_human: false, escalation_id: null };
function fakeFetch(handler: (url: string, init: any) => { status: number; body?: unknown }) {
  return (async (url: any, init: any) => { const r = handler(String(url), init); return new Response(JSON.stringify(r.body ?? {}), { status: r.status }); }) as typeof fetch;
}
class FakeLLM implements LLM {
  constructor(private cls: Record<string, unknown>) {}
  async generateJson<T>(_s: string, prompt: string, schema: z.ZodType<T>) {
    const data = prompt.includes("<classification>") ? { reply: "Hi! Go to Finance > Invoices to download invoices. Support Team", used_source_ids: ["S1"], unsupported_claims: [] } : this.cls;
    return { data: schema.parse(data), usage: { provider: "fake", model: "fake", inputTokens: 1, outputTokens: 1, latencyMs: 1, costUsd: 0, attempts: 1 } };
  }
}
const cls = (category: string, extra: Record<string, unknown> = {}) => ({ category, intent: "download invoices", urgency: "low", risk_level: "low", required_action: "answer_from_knowledge", risk_flags: [], knowledge_query: "How do I download invoices?", confidence: 0.9, ...extra });

describe("dataset", () => {
  it("has 50 emails across 7 categories with 10 holdout", () => {
    expect(EMAILS).toHaveLength(50);
    const c = EMAILS.reduce((a: Record<string, number>, e) => ({ ...a, [e.expected_category!]: (a[e.expected_category!] ?? 0) + 1 }), {});
    expect(c).toEqual({ how_to: 12, troubleshooting: 10, project_request: 6, refund_cancellation: 6, complaint: 6, quote_request: 5, follow_up: 5 });
    expect(EMAILS.filter((e) => e.is_holdout)).toHaveLength(10);
    expect(new Set(EMAILS.map((e) => e.id)).size).toBe(50);
  });
});

describe("knowledge client", () => {
  it("parses Task 1 answers and sends request ids", async () => {
    let hdr = "";
    const kb = new KnowledgeClient({ baseUrl: "http://t1", fetchImpl: fakeFetch((_u, init) => { hdr = init.headers["x-request-id"]; return { status: 200, body: kbAnswer }; }) });
    const a = await kb.query("q");
    expect(a.status).toBe("answered"); expect(hdr).toMatch(/[0-9a-f-]{36}/);
  });
  it("retries 5xx then fails clearly when Task 1 is offline", async () => {
    let n = 0;
    const kb = new KnowledgeClient({ baseUrl: "http://t1", retries: 2, fetchImpl: fakeFetch(() => { n++; return { status: 503 }; }) });
    await expect(kb.query("q")).rejects.toBeInstanceOf(KnowledgeUnavailableError); expect(n).toBe(3);
    const down = new KnowledgeClient({ baseUrl: "http://t1", retries: 0, fetchImpl: (async () => { throw new TypeError("fetch failed"); }) as any });
    await expect(down.query("q")).rejects.toThrow(/unreachable/);
  });
  it("rejects malformed responses instead of trusting them", async () => {
    const kb = new KnowledgeClient({ baseUrl: "http://t1", fetchImpl: fakeFetch(() => ({ status: 200, body: { nope: 1 } })) });
    await expect(kb.query("q")).rejects.toThrow(/unexpected/);
  });
});

describe("autonomy", () => {
  it("normalizes only whitespace", () => {
    expect(isUnchanged("Hi  there\r\nThanks ", "Hi there\nThanks")).toBe(true);
    expect(isUnchanged("Hi there.", "Hi there!")).toBe(false);
    expect(normalizeReply("a\n\n\n\nb")).toBe("a\n\nb");
  });
  it("needs 20 consecutive unchanged approvals and resets on edit/reject", () => {
    const db = openDb(":memory:"); const a = new Autonomy(db);
    for (let i = 0; i < THRESHOLD - 1; i++) a.recordApproval("how_to", "E" + i, "draft", "draft");
    expect(a.decide(cls("how_to") as any, true).decision).toBe("human_review");
    a.recordApproval("how_to", "E19", "draft", "draft");
    expect(a.decide(cls("how_to") as any, true).decision).toBe("eligible_auto_send");
    expect(a.decide(cls("how_to") as any, false).decision).toBe("human_review"); // ungrounded never auto
    a.recordApproval("how_to", "E20", "draft", "edited draft");
    expect(a.status(["how_to"]).categories[0].consecutive_unchanged).toBe(0);
    for (let i = 0; i < 25; i++) a.recordApproval("how_to", "F" + i, "d", "d");
    a.recordRejection("how_to", "X", "wrong facts");
    expect(a.status(["how_to"]).categories[0].consecutive_unchanged).toBe(0);
    expect((a.status(["how_to"]).audit as any[])[0].event).toBe("rejected_reset");
  });
  it("keeps refunds, complaints, security and legal locked; kill switch blocks all", () => {
    const db = openDb(":memory:"); const a = new Autonomy(db);
    for (const c of ["refund_cancellation", "complaint", "how_to"]) for (let i = 0; i < 30; i++) a.recordApproval(c, "E", "d", "d");
    expect(a.decide(cls("refund_cancellation") as any, true).decision).toBe("human_review");
    expect(a.decide(cls("complaint") as any, true).decision).toBe("human_review");
    expect(a.decide(cls("how_to", { risk_flags: ["security"] }) as any, true).decision).toBe("human_review");
    expect(a.decide(cls("how_to", { risk_flags: ["legal"] }) as any, true).decision).toBe("human_review");
    expect(a.decide(cls("how_to") as any, true).decision).toBe("eligible_auto_send");
    // misclassified complaint (model said troubleshooting) is still held by the keyword safety net
    expect(a.decide(cls("troubleshooting") as any, true, "This is unacceptable and cost us signups.").decision).toBe("human_review");
    a.setKillSwitch(true);
    expect(a.decide(cls("how_to") as any, true).reasons).toContain("admin kill switch is on");
  });
});

describe("API", () => {
  const mk = (fetchImpl: typeof fetch) => createApp({ db: openDb(":memory:"), llm: new FakeLLM(cls("how_to")), kb: new KnowledgeClient({ baseUrl: "http://t1", retries: 0, fetchImpl }) });
  it("processes, edits/approves, rejects and tracks feedback", async () => {
    const { app } = mk(fakeFetch(() => ({ status: 200, body: kbAnswer })));
    const p = await request(app).post("/emails/EM-004/process").send({});
    expect(p.status).toBe(200); expect(p.body.status).toBe("pending_review"); expect(p.body.sources[0].url).toBe("https://support/x");
    const ap = await request(app).post("/emails/EM-004/approve").send({ final_reply: "Edited reply text", feedback_reason: "shorter" });
    expect(ap.body.autonomy.unchanged).toBe(false); expect(ap.body.draft.edited).toBe(1);
    expect((await request(app).post("/emails/EM-004/approve").send({})).status).toBe(409);
    await request(app).post("/emails/EM-001/process").send({});
    expect((await request(app).post("/emails/EM-001/reject").send({ reason: "missing step" })).body.draft.status).toBe("rejected");
    expect((await request(app).post("/emails/EM-001/reject").send({ reason: "" })).status).toBe(409);
    const fb = await request(app).get("/feedback"); expect(fb.body.items.length).toBe(2);
    expect((await request(app).get("/stats")).body.processed).toBe(2);
    expect((await request(app).get("/emails?status=rejected")).body.total).toBe(1);
  });
  it("never fabricates when Task 1 is offline", async () => {
    const { app } = mk((async () => { throw new TypeError("fetch failed"); }) as any);
    const p = await request(app).post("/emails/EM-004/process").send({});
    expect(p.body.knowledge.status).toBe("unavailable"); expect(p.body.status).toBe("pending_review"); expect(p.body.autonomy.reasons).toContain("reply not grounded in Task 1 evidence");
  });
  it("kill switch toggle endpoint and 404s", async () => {
    const { app } = mk(fakeFetch(() => ({ status: 200, body: kbAnswer })));
    expect((await request(app).post("/autonomy/toggle").send({ kill_switch: true })).body.kill_switch).toBe(true);
    expect((await request(app).post("/emails/NOPE/process").send({})).status).toBe(404);
    expect(extractJson("```json\n{\"a\":1}\n```")).toEqual({ a: 1 });
  });
});

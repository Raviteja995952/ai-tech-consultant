import Database from "better-sqlite3";
import fs from "node:fs";
import path from "node:path";

export type DB = Database.Database;
export function openDb(file: string): DB {
  if (file !== ":memory:") fs.mkdirSync(path.dirname(file), { recursive: true });
  const db = new Database(file);
  db.pragma("journal_mode = WAL");
  db.exec(`
  CREATE TABLE IF NOT EXISTS drafts(id INTEGER PRIMARY KEY AUTOINCREMENT, email_id TEXT NOT NULL, prompt_version TEXT NOT NULL,
    original_email TEXT NOT NULL, predicted_category TEXT, classification_json TEXT, knowledge_json TEXT, sources_json TEXT,
    generated_draft TEXT, human_edited_reply TEXT, final_reply TEXT, status TEXT NOT NULL, edited INTEGER, feedback_reason TEXT,
    reviewer TEXT, model TEXT, usage_json TEXT, autonomy_decision TEXT, created_at TEXT NOT NULL, decided_at TEXT);
  CREATE TABLE IF NOT EXISTS autonomy(category TEXT PRIMARY KEY, consecutive_unchanged INTEGER NOT NULL DEFAULT 0,
    total_approved INTEGER NOT NULL DEFAULT 0, total_edited INTEGER NOT NULL DEFAULT 0, total_rejected INTEGER NOT NULL DEFAULT 0, updated_at TEXT);
  CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT NOT NULL, category TEXT, email_id TEXT, detail TEXT, created_at TEXT NOT NULL);
  CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
  CREATE TABLE IF NOT EXISTS llm_calls(id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT, model TEXT, input_tokens INTEGER, output_tokens INTEGER, latency_ms INTEGER, cost_usd REAL, ok INTEGER, error TEXT, created_at TEXT);`);
  return db;
}
export const nowIso = () => new Date().toISOString();

export interface DraftRow { id: number; email_id: string; prompt_version: string; original_email: string; predicted_category: string | null; classification_json: string | null; knowledge_json: string | null; sources_json: string | null; generated_draft: string | null; human_edited_reply: string | null; final_reply: string | null; status: string; edited: number | null; feedback_reason: string | null; reviewer: string | null; model: string | null; usage_json: string | null; autonomy_decision: string | null; created_at: string; decided_at: string | null }

export class FeedbackStore {
  constructor(public readonly db: DB) {}
  insertDraft(d: Omit<DraftRow, "id" | "created_at" | "decided_at" | "human_edited_reply" | "final_reply" | "edited" | "feedback_reason" | "reviewer">): number {
    const r = this.db.prepare(`INSERT INTO drafts(email_id,prompt_version,original_email,predicted_category,classification_json,knowledge_json,sources_json,generated_draft,status,model,usage_json,autonomy_decision,created_at)
      VALUES(@email_id,@prompt_version,@original_email,@predicted_category,@classification_json,@knowledge_json,@sources_json,@generated_draft,@status,@model,@usage_json,@autonomy_decision,@created_at)`).run({ ...d, created_at: nowIso() });
    return Number(r.lastInsertRowid);
  }
  latestForEmail(emailId: string): DraftRow | undefined {
    return this.db.prepare("SELECT * FROM drafts WHERE email_id=? ORDER BY id DESC LIMIT 1").get(emailId) as DraftRow | undefined;
  }
  get(id: number) { return this.db.prepare("SELECT * FROM drafts WHERE id=?").get(id) as DraftRow | undefined; }
  decide(id: number, v: { status: string; final_reply?: string | null; human_edited_reply?: string | null; edited?: boolean; feedback_reason?: string | null; reviewer?: string | null }) {
    this.db.prepare("UPDATE drafts SET status=?, final_reply=?, human_edited_reply=?, edited=?, feedback_reason=?, reviewer=?, decided_at=? WHERE id=?")
      .run(v.status, v.final_reply ?? null, v.human_edited_reply ?? null, v.edited == null ? null : Number(v.edited), v.feedback_reason ?? null, v.reviewer ?? null, nowIso(), id);
  }
  list(limit = 200) { return this.db.prepare("SELECT * FROM drafts ORDER BY id DESC LIMIT ?").all(limit) as DraftRow[]; }
  recentFeedback(category: string, n = 3): string[] {
    return (this.db.prepare("SELECT feedback_reason FROM drafts WHERE predicted_category=? AND feedback_reason IS NOT NULL AND feedback_reason<>'' ORDER BY id DESC LIMIT ?").all(category, n) as { feedback_reason: string }[]).map((r) => r.feedback_reason);
  }
  logLlm(u: { provider: string; model: string; inputTokens: number; outputTokens: number; latencyMs: number; costUsd: number; ok: boolean; error?: string }) {
    this.db.prepare("INSERT INTO llm_calls(provider,model,input_tokens,output_tokens,latency_ms,cost_usd,ok,error,created_at) VALUES(?,?,?,?,?,?,?,?,?)")
      .run(u.provider, u.model, u.inputTokens, u.outputTokens, u.latencyMs, u.costUsd, Number(u.ok), u.error ?? null, nowIso());
  }
}

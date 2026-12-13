/** Auditable "20 consecutive unchanged approvals" tracker with hard safety locks and an admin kill switch. */
import { nowIso, type DB } from "./store.js";
import type { Classification } from "../email/classifier.js";

export const THRESHOLD = 20;
export const LOCKED_CATEGORIES = new Set(["refund_cancellation", "complaint"]);
export const LOCKED_FLAGS = new Set(["security", "legal", "prompt_injection"]);

/** Normalization is deliberately minimal: only whitespace/line-ending differences count as "unchanged". */
export function normalizeReply(s: string): string {
  return s.replace(/\r\n?/g, "\n").split("\n").map((l) => l.trim().replace(/[ \t]+/g, " ")).join("\n").replace(/\n{3,}/g, "\n\n").trim();
}
export function isUnchanged(draft: string, final: string) { return normalizeReply(draft) === normalizeReply(final); }

export function lineDiff(a: string, b: string): { removed: string[]; added: string[] } {
  const A = normalizeReply(a).split("\n"), B = normalizeReply(b).split("\n");
  return { removed: A.filter((l) => !B.includes(l)), added: B.filter((l) => !A.includes(l)) };
}

/** Deterministic safety net: catches sensitive emails even when the model misclassifies them. */
const SENSITIVE = /\b(refund|chargeback|cancel|cancellation|lawyer|legal|lawsuit|gdpr|breach|hacked|password|unacceptable|disappointed|complain|billed|billing error)\b/i;
export function sensitiveKeywords(text: string): boolean { return SENSITIVE.test(text); }

export class Autonomy {
  constructor(private db: DB) {}
  private audit(event: string, category: string | null, emailId: string | null, detail: unknown) {
    this.db.prepare("INSERT INTO audit_log(event,category,email_id,detail,created_at) VALUES(?,?,?,?,?)").run(event, category, emailId, JSON.stringify(detail), nowIso());
  }
  private row(category: string) {
    this.db.prepare("INSERT OR IGNORE INTO autonomy(category,updated_at) VALUES(?,?)").run(category, nowIso());
    return this.db.prepare("SELECT * FROM autonomy WHERE category=?").get(category) as { category: string; consecutive_unchanged: number; total_approved: number; total_edited: number; total_rejected: number };
  }
  killSwitch(): boolean { const r = this.db.prepare("SELECT value FROM settings WHERE key='kill_switch'").get() as { value: string } | undefined; return r ? r.value === "on" : false; }
  setKillSwitch(on: boolean, actor = "admin") {
    this.db.prepare("INSERT INTO settings(key,value) VALUES('kill_switch',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value").run(on ? "on" : "off");
    this.audit(on ? "kill_switch_on" : "kill_switch_off", null, null, { actor });
  }
  /** Decides whether a fresh draft may skip human review. Never true for locked categories/flags or when the kill switch is on. */
  decide(cls: Classification, knowledgeOk: boolean, emailText = ""): { decision: "human_review" | "eligible_auto_send"; reasons: string[] } {
    const r = this.row(cls.category); const reasons: string[] = [];
    if (this.killSwitch()) reasons.push("admin kill switch is on");
    if (LOCKED_CATEGORIES.has(cls.category)) reasons.push(`category ${cls.category} is permanently locked to human review`);
    for (const fl of cls.risk_flags) if (LOCKED_FLAGS.has(fl)) reasons.push(`risk flag: ${fl}`);
    if (cls.risk_level === "high") reasons.push("high risk email");
    if (emailText && sensitiveKeywords(emailText)) reasons.push("sensitive keywords (refund/legal/security/complaint) detected");
    if (!knowledgeOk) reasons.push("reply not grounded in Task 1 evidence");
    if (r.consecutive_unchanged < THRESHOLD) reasons.push(`${r.consecutive_unchanged}/${THRESHOLD} consecutive unchanged approvals`);
    return { decision: reasons.length ? "human_review" : "eligible_auto_send", reasons };
  }
  recordApproval(category: string, emailId: string, draft: string, final: string) {
    const r = this.row(category);
    const unchanged = isUnchanged(draft, final);
    const next = unchanged ? r.consecutive_unchanged + 1 : 0;
    this.db.prepare("UPDATE autonomy SET consecutive_unchanged=?, total_approved=total_approved+1, total_edited=total_edited+?, updated_at=? WHERE category=?").run(next, unchanged ? 0 : 1, nowIso(), category);
    this.audit(unchanged ? "approved_unchanged" : "approved_edited_reset", category, emailId, { before: r.consecutive_unchanged, after: next, diff: unchanged ? null : lineDiff(draft, final) });
    return { unchanged, consecutive_unchanged: next };
  }
  recordRejection(category: string, emailId: string, reason: string) {
    const r = this.row(category);
    this.db.prepare("UPDATE autonomy SET consecutive_unchanged=0, total_rejected=total_rejected+1, updated_at=? WHERE category=?").run(nowIso(), category);
    this.audit("rejected_reset", category, emailId, { before: r.consecutive_unchanged, after: 0, reason });
  }
  status(categories: readonly string[]) {
    return { threshold: THRESHOLD, kill_switch: this.killSwitch(), categories: categories.map((c) => { const r = this.row(c); const locked = LOCKED_CATEGORIES.has(c);
      return { ...r, locked, eligible: !locked && !this.killSwitch() && r.consecutive_unchanged >= THRESHOLD, remaining: Math.max(0, THRESHOLD - r.consecutive_unchanged) }; }),
      audit: this.db.prepare("SELECT * FROM audit_log ORDER BY id DESC LIMIT 50").all() };
  }
}

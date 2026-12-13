/** Typed HTTP client for Task 1 (Knowledge Brain). The Inbox Agent never touches Task 1's storage directly. */
import { randomUUID } from "node:crypto";
import { z } from "zod";

export const CitationSchema = z.object({ source_id: z.string(), url: z.string(), title: z.string().nullable().optional(), section: z.string().nullable().optional(), source_type: z.string().optional(), snippet: z.string().optional() });
export const KnowledgeAnswerSchema = z.object({
  request_id: z.string(), question: z.string(), status: z.enum(["answered", "insufficient_evidence"]), answer: z.string(),
  citations: z.array(CitationSchema), needs_human: z.boolean(), escalation_id: z.number().nullable().optional(),
  confidence: z.number().optional(), model: z.string().nullable().optional(), latency_ms: z.number().optional(),
});
export type KnowledgeAnswer = z.infer<typeof KnowledgeAnswerSchema>;
export type Citation = z.infer<typeof CitationSchema>;

export class KnowledgeUnavailableError extends Error {
  constructor(message: string, public readonly requestId: string) { super(message); }
}

export interface KnowledgeClientOptions { baseUrl: string; timeoutMs?: number; retries?: number; fetchImpl?: typeof fetch }

export class KnowledgeClient {
  private readonly baseUrl: string; private readonly timeoutMs: number; private readonly retries: number; private readonly fetchImpl: typeof fetch;
  constructor(o: KnowledgeClientOptions) {
    this.baseUrl = o.baseUrl.replace(/\/$/, ""); this.timeoutMs = o.timeoutMs ?? 45000; this.retries = o.retries ?? 2; this.fetchImpl = o.fetchImpl ?? fetch;
  }
  private async request<T>(method: string, path: string, schema: z.ZodType<T>, body?: unknown, requestId: string = randomUUID()): Promise<T> {
    let last = "";
    for (let attempt = 0; attempt <= this.retries; attempt++) {
      try {
        const r = await this.fetchImpl(this.baseUrl + path, { method, headers: { "content-type": "application/json", "x-request-id": requestId }, body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(this.timeoutMs) });
        if (r.status >= 500 || r.status === 429) { last = `Task 1 returned HTTP ${r.status}`; }
        else if (!r.ok) throw new KnowledgeUnavailableError(`Task 1 rejected request: HTTP ${r.status}`, requestId);
        else {
          const parsed = schema.safeParse(await r.json());
          if (!parsed.success) throw new KnowledgeUnavailableError("Task 1 returned an unexpected response shape", requestId);
          return parsed.data;
        }
      } catch (e: any) {
        if (e instanceof KnowledgeUnavailableError) throw e;
        last = e?.name === "TimeoutError" ? `Task 1 timed out after ${this.timeoutMs}ms` : `Task 1 unreachable: ${e?.message ?? e}`;
      }
      if (attempt < this.retries) await new Promise((res) => setTimeout(res, 400 * 2 ** attempt));
    }
    throw new KnowledgeUnavailableError(last, requestId);
  }
  query(question: string, opts: { mode?: "hybrid" | "vector" | "keyword"; autoEscalate?: boolean; requestId?: string } = {}) {
    return this.request("POST", "/query", KnowledgeAnswerSchema, { question, mode: opts.mode ?? "hybrid", auto_escalate: opts.autoEscalate ?? false, source: "inbox-agent" }, opts.requestId);
  }
  escalate(question: string, reason: string, context: Record<string, unknown>) {
    return this.request("POST", "/escalations", z.object({ id: z.number(), status: z.string() }).passthrough(), { question, reason, context, source: "inbox-agent" });
  }
  health() { return this.request("GET", "/health", z.object({ status: z.string() }).passthrough()); }
}

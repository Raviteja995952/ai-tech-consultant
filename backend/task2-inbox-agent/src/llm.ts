/** Provider-neutral LLM layer (Anthropic Claude or Google Gemini) returning validated JSON plus usage. */
import { z } from "zod";

export type Tier = "fast" | "strong";
export interface LLMUsage { provider: string; model: string; inputTokens: number; outputTokens: number; latencyMs: number; costUsd: number; attempts: number }
export interface LLM { generateJson<T>(system: string, prompt: string, schema: z.ZodType<T>, opts?: { tier?: Tier; model?: string; maxTokens?: number }): Promise<{ data: T; usage: LLMUsage }> }

const PRICES: Record<string, [number, number]> = {
  "gemini-2.5-flash": [0.3, 2.5], "gemini-2.5-pro": [1.25, 10], "gemini-2.5-flash-lite": [0.1, 0.4], "gemini-flash-lite-latest": [0.1, 0.4],
  "claude-sonnet-4-20250514": [3, 15], "claude-haiku-4-5-20251001": [1, 5],
};
export class AINotConfigured extends Error {}

export function resolveProvider(): "anthropic" | "gemini" | "none" {
  const p = (process.env.AI_PROVIDER ?? "").trim().toLowerCase();
  if (p === "anthropic" || p === "gemini") return p;
  if ((process.env.ANTHROPIC_API_KEY ?? "").trim()) return "anthropic";
  if ((process.env.GEMINI_API_KEY ?? "").trim()) return "gemini";
  return "none";
}
export function modelFor(tier: Tier = "fast", provider = resolveProvider()): string {
  const e = process.env;
  if (provider === "anthropic") return tier === "fast" ? e.ANTHROPIC_MODEL_FAST || "claude-haiku-4-5-20251001" : e.ANTHROPIC_MODEL_STRONG || "claude-sonnet-4-20250514";
  return tier === "fast" ? e.GEMINI_MODEL_FAST || "gemini-2.5-flash" : e.GEMINI_MODEL_STRONG || "gemini-2.5-pro";
}
export function extractJson(text: string): unknown {
  let t = text.trim().replace(/^```(?:json)?\s*|\s*```$/g, "");
  try { return JSON.parse(t); } catch {
    const s = t.indexOf("{"), e = t.lastIndexOf("}");
    if (s >= 0 && e > s) return JSON.parse(t.slice(s, e + 1));
    throw new Error("invalid JSON");
  }
}
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export class ProviderLLM implements LLM {
  constructor(private onCall?: (u: LLMUsage & { purpose?: string; ok: boolean; error?: string }) => void) {}
  async generateJson<T>(system: string, prompt: string, schema: z.ZodType<T>, opts: { tier?: Tier; model?: string; maxTokens?: number } = {}) {
    const provider = resolveProvider();
    if (provider === "none") throw new AINotConfigured("No AI provider configured: set GEMINI_API_KEY or ANTHROPIC_API_KEY");
    const model = opts.model ?? modelFor(opts.tier ?? "fast", provider);
    const t0 = Date.now();
    let lastErr: Error = new Error("LLM failed");
    let p = prompt;
    const maxAttempts = Math.max(1, Number(process.env.LLM_MAX_ATTEMPTS ?? 4));
    for (let attempt = 1; attempt <= maxAttempts; attempt++) {
      try {
        const { text, inTok, outTok } = provider === "anthropic" ? await this.anthropic(system, p, model, opts.maxTokens ?? 1500) : await this.gemini(system, p, model, opts.maxTokens ?? 1500);
        let parsed: unknown;
        try { parsed = extractJson(text); } catch { lastErr = new Error("invalid JSON from model"); p = prompt + "\n\nReturn ONLY one valid JSON object."; continue; }
        if (Array.isArray(parsed) && parsed.length) parsed = parsed[0];
        const v = schema.safeParse(parsed);
        if (!v.success) { lastErr = new Error("schema validation failed: " + v.error.issues.slice(0, 3).map((i) => i.path.join(".") + " " + i.message).join("; ")); p = prompt + "\n\nYour previous JSON failed validation (" + lastErr.message + "). Return corrected JSON only."; continue; }
        const [pi, po] = PRICES[model] ?? [0, 0];
        const usage: LLMUsage = { provider, model, inputTokens: inTok, outputTokens: outTok, latencyMs: Date.now() - t0, attempts: attempt, costUsd: +(inTok / 1e6 * pi + outTok / 1e6 * po).toFixed(6) };
        this.onCall?.({ ...usage, ok: true });
        return { data: v.data, usage };
      } catch (e: any) {
        lastErr = e;
        const status = e?.status as number | undefined;
        if (status && ![429, 500, 502, 503, 504, 529].includes(status)) break;
        if (attempt < maxAttempts) await sleep(Math.min(2 ** attempt * 1000, 20000));
      }
    }
    this.onCall?.({ provider, model, inputTokens: 0, outputTokens: 0, latencyMs: Date.now() - t0, costUsd: 0, attempts: maxAttempts, ok: false, error: lastErr.message });
    throw lastErr;
  }
  private async post(url: string, headers: Record<string, string>, body: unknown) {
    const r = await fetch(url, { method: "POST", headers: { "content-type": "application/json", ...headers }, body: JSON.stringify(body), signal: AbortSignal.timeout(90000) });
    if (!r.ok) { const err: any = new Error(`HTTP ${r.status}: ${(await r.text()).slice(0, 200)}`); err.status = r.status; throw err; }
    return r.json() as Promise<any>;
  }
  private async gemini(system: string, prompt: string, model: string, maxTokens: number) {
    const gen: any = { temperature: 0.2, maxOutputTokens: maxTokens, responseMimeType: "application/json" };
    if (model.includes("pro")) { gen.thinkingConfig = { thinkingBudget: 1024 }; gen.maxOutputTokens = maxTokens + 1024; }
    else if (model.includes("2.5")) gen.thinkingConfig = { thinkingBudget: 0 };
    const d = await this.post(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`, { "x-goog-api-key": (process.env.GEMINI_API_KEY ?? "").trim() },
      { systemInstruction: { parts: [{ text: system }] }, contents: [{ role: "user", parts: [{ text: prompt }] }], generationConfig: gen });
    const parts = d.candidates?.[0]?.content?.parts ?? [];
    const u = d.usageMetadata ?? {};
    return { text: parts.filter((x: any) => !x.thought).map((x: any) => x.text ?? "").join(""), inTok: u.promptTokenCount ?? 0, outTok: (u.candidatesTokenCount ?? 0) + (u.thoughtsTokenCount ?? 0) };
  }
  private async anthropic(system: string, prompt: string, model: string, maxTokens: number) {
    const d = await this.post("https://api.anthropic.com/v1/messages", { "x-api-key": (process.env.ANTHROPIC_API_KEY ?? "").trim(), "anthropic-version": "2023-06-01" },
      { model, system, max_tokens: maxTokens, temperature: 0.2, messages: [{ role: "user", content: prompt + "\n\nRespond with a single JSON object only." }] });
    return { text: (d.content ?? []).filter((b: any) => b.type === "text").map((b: any) => b.text).join(""), inTok: d.usage?.input_tokens ?? 0, outTok: d.usage?.output_tokens ?? 0 };
  }
}

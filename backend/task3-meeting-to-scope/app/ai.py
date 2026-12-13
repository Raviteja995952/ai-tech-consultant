"""Provider-neutral LLM layer: Anthropic Claude or Google Gemini, selected via env vars."""
import base64
import json
import os
import re
import time
from dataclasses import dataclass
from typing import Callable, Optional

import httpx

PRICES = {  # USD per 1M tokens (input, output), public list prices used for cost estimates
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.0),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-flash-lite-latest": (0.10, 0.40),
    "claude-sonnet-4-20250514": (3.0, 15.0),
    "claude-haiku-4-5-20251001": (1.0, 5.0),
}


class AIError(Exception):
    pass


class AINotConfigured(AIError):
    pass


@dataclass
class LLMResult:
    data: dict
    text: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    attempts: int
    cost_usd: float


def resolve_provider() -> str:
    p = os.getenv("AI_PROVIDER", "").strip().lower()
    if p in ("anthropic", "gemini"):
        return p
    if os.getenv("ANTHROPIC_API_KEY", "").strip():
        return "anthropic"
    if os.getenv("GEMINI_API_KEY", "").strip():
        return "gemini"
    return "none"


def model_for(tier: str = "fast", provider: Optional[str] = None) -> str:
    provider = provider or resolve_provider()
    if provider == "anthropic":
        return os.getenv(f"ANTHROPIC_MODEL_{tier.upper()}", "claude-haiku-4-5-20251001" if tier == "fast" else "claude-sonnet-4-20250514")
    return os.getenv(f"GEMINI_MODEL_{tier.upper()}", "gemini-2.5-flash" if tier == "fast" else "gemini-2.5-pro")


def extract_json(text: str) -> dict:
    d = _extract(text)
    if isinstance(d, list) and d and isinstance(d[0], dict):
        d = d[0]
    if not isinstance(d, dict):
        raise ValueError("model JSON is not an object")
    return d


def _extract(text: str):
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        s, e = t.find("{"), t.rfind("}")
        if s >= 0 and e > s:
            return json.loads(t[s:e + 1])
        raise


class LLM:
    """generate_json() returns parsed JSON plus usage metrics; retries 429/5xx/timeouts with backoff."""

    def __init__(self, on_call: Optional[Callable[[dict], None]] = None, timeout: float = 90.0):
        self.on_call = on_call
        self.timeout = timeout

    @property
    def provider(self) -> str:
        return resolve_provider()

    def generate_json(self, system: str, prompt: str, *, tier: str = "fast", model: Optional[str] = None,
                      images: Optional[list] = None, max_tokens: int = 2048, temperature: float = 0.2,
                      purpose: str = "generic") -> LLMResult:
        provider = self.provider
        if provider == "none":
            raise AINotConfigured("No AI provider configured: set GEMINI_API_KEY or ANTHROPIC_API_KEY in .env")
        model = model or model_for(tier, provider)
        last_err = None
        t0 = time.time()
        max_attempts = max(1, int(os.getenv("LLM_MAX_ATTEMPTS", "4")))
        for attempt in range(1, max_attempts + 1):
            try:
                text, tin, tout = (self._anthropic if provider == "anthropic" else self._gemini)(
                    system, prompt, model, images or [], max_tokens, temperature)
                try:
                    data = extract_json(text)
                except (json.JSONDecodeError, ValueError):
                    last_err = AIError("Model returned invalid JSON")
                    prompt = prompt + "\n\nIMPORTANT: Your previous output was not valid JSON. Return ONLY one valid JSON object."
                    continue
                pin, pout = PRICES.get(model, (0, 0))
                res = LLMResult(data, text, provider, model, tin, tout, int((time.time() - t0) * 1000), attempt,
                                round(tin / 1e6 * pin + tout / 1e6 * pout, 6))
                self._log(purpose, res, True, None)
                return res
            except httpx.HTTPStatusError as e:
                code = e.response.status_code
                last_err = AIError(f"{provider} HTTP {code}: {e.response.text[:300]}")
                if code not in (429, 500, 502, 503, 504, 529):
                    break
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last_err = AIError(f"{provider} network error: {e}")
            if attempt < max_attempts:
                time.sleep(min(2 ** attempt, 20))
        self._log(purpose, None, False, str(last_err), provider, model, int((time.time() - t0) * 1000))
        raise last_err or AIError("LLM call failed")

    def _log(self, purpose, res, ok, error, provider=None, model=None, latency=0):
        if not self.on_call:
            return
        try:
            self.on_call({"purpose": purpose, "provider": res.provider if res else provider,
                          "model": res.model if res else model, "input_tokens": res.input_tokens if res else 0,
                          "output_tokens": res.output_tokens if res else 0,
                          "latency_ms": res.latency_ms if res else latency, "cost_usd": res.cost_usd if res else 0,
                          "ok": ok, "error": error})
        except Exception:
            pass

    def _gemini(self, system, prompt, model, images, max_tokens, temperature):
        parts = [{"inline_data": {"mime_type": m, "data": base64.b64encode(b).decode()}} for b, m in images]
        parts.append({"text": prompt})
        gen = {"temperature": temperature, "maxOutputTokens": max_tokens, "responseMimeType": "application/json"}
        if "pro" in model:
            gen["thinkingConfig"] = {"thinkingBudget": 1024}
            gen["maxOutputTokens"] = max_tokens + 1024
        elif "2.5" in model:
            gen["thinkingConfig"] = {"thinkingBudget": 0}
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": parts}], "generationConfig": gen}
        r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                       headers={"x-goog-api-key": os.getenv("GEMINI_API_KEY", "").strip()}, json=body, timeout=self.timeout)
        r.raise_for_status()
        d = r.json()
        cands = d.get("candidates") or []
        if not cands:
            raise AIError(f"Gemini returned no candidates: {str(d.get('promptFeedback'))[:200]}")
        text = "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", []) if not p.get("thought"))
        u = d.get("usageMetadata", {})
        return text, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)

    def _anthropic(self, system, prompt, model, images, max_tokens, temperature):
        content = [{"type": "image", "source": {"type": "base64", "media_type": m, "data": base64.b64encode(b).decode()}}
                   for b, m in images]
        content.append({"type": "text", "text": prompt + "\n\nRespond with a single JSON object only."})
        r = httpx.post("https://api.anthropic.com/v1/messages",
                       headers={"x-api-key": os.getenv("ANTHROPIC_API_KEY", "").strip(), "anthropic-version": "2023-06-01"},
                       json={"model": model, "system": system, "max_tokens": max_tokens, "temperature": temperature,
                             "messages": [{"role": "user", "content": content}]}, timeout=self.timeout)
        r.raise_for_status()
        d = r.json()
        text = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
        u = d.get("usage", {})
        return text, u.get("input_tokens", 0), u.get("output_tokens", 0)

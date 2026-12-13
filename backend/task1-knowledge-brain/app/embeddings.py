"""Dense embeddings: Gemini gemini-embedding-001 (768-d) or a deterministic local hashing fallback."""
import hashlib
import os
import re
import time

import httpx
import numpy as np

DIM = int(os.getenv("EMBEDDING_DIM", "768") or 768)
TOKEN = re.compile(r"[a-z0-9]+")


def embedding_backend() -> str:
    p = os.getenv("EMBEDDING_PROVIDER", "auto").strip().lower()
    if p in ("gemini", "hash"):
        return p
    return "gemini" if os.getenv("GEMINI_API_KEY", "").strip() else "hash"


def model_name(backend: str | None = None) -> str:
    backend = backend or embedding_backend()
    return os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001") + f"@{DIM}" if backend == "gemini" else f"hash-{DIM}"


def _normalize(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=1, keepdims=True)
    n[n == 0] = 1
    return (m / n).astype(np.float32)


def hash_embed(texts: list[str]) -> np.ndarray:
    out = np.zeros((len(texts), DIM), dtype=np.float32)
    for i, t in enumerate(texts):
        toks = TOKEN.findall(t.lower())
        grams = toks + [a + "_" + b for a, b in zip(toks, toks[1:])]
        for g in grams:
            h = int.from_bytes(hashlib.md5(g.encode()).digest()[:8], "little")
            out[i, h % DIM] += 1.0 if (h >> 63) & 1 else -1.0
    return _normalize(out)


def gemini_embed(texts: list[str], task: str) -> np.ndarray:
    model = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
    key = os.getenv("GEMINI_API_KEY", "").strip()
    vecs = []
    for i in range(0, len(texts), 64):
        batch = texts[i:i + 64]
        body = {"requests": [{"model": f"models/{model}", "content": {"parts": [{"text": t[:8000]}]},
                              "taskType": task, "outputDimensionality": DIM} for t in batch]}
        for attempt in range(5):
            r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents",
                           headers={"x-goog-api-key": key}, json=body, timeout=60)
            if r.status_code in (429, 500, 503) and attempt < 4:
                time.sleep(2 ** (attempt + 1))
                continue
            r.raise_for_status()
            break
        vecs.extend(e["values"] for e in r.json()["embeddings"])
    return _normalize(np.array(vecs, dtype=np.float32))


def embed(texts: list[str], task: str = "RETRIEVAL_DOCUMENT", backend: str | None = None) -> tuple[np.ndarray, str]:
    backend = backend or embedding_backend()
    if not texts:
        return np.zeros((0, DIM), dtype=np.float32), model_name(backend)
    if backend == "gemini":
        return gemini_embed(texts, task), model_name("gemini")
    return hash_embed(texts), model_name("hash")

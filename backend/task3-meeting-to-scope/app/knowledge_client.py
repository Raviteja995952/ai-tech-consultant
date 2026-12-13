"""HTTP client for Task 1. Task 3 never reads Task 1's database."""
import os
import uuid

import httpx


class KnowledgeUnavailable(Exception):
    pass


class KnowledgeClient:
    def __init__(self, base_url: str | None = None, timeout: float = 60.0, retries: int = 1, transport=None):
        self.base = (base_url or os.getenv("TASK1_URL", "http://localhost:8001")).rstrip("/")
        self.timeout, self.retries, self.transport = timeout, retries, transport

    def query(self, question: str) -> dict:
        rid = str(uuid.uuid4())
        last = ""
        for _ in range(self.retries + 1):
            try:
                with httpx.Client(timeout=self.timeout, transport=self.transport) as c:
                    r = c.post(f"{self.base}/query", json={"question": question, "auto_escalate": False, "source": "meeting-to-scope", "top_k": 5},
                               headers={"x-request-id": rid})
                if r.status_code < 500 and r.status_code != 429:
                    r.raise_for_status()
                    d = r.json()
                    if "status" not in d or "citations" not in d:
                        raise KnowledgeUnavailable("unexpected Task 1 response shape")
                    return d
                last = f"Task 1 HTTP {r.status_code}"
            except httpx.HTTPError as e:
                last = f"Task 1 unreachable: {e.__class__.__name__}"
        raise KnowledgeUnavailable(last)

    def health(self) -> dict:
        try:
            with httpx.Client(timeout=5, transport=self.transport) as c:
                return c.get(f"{self.base}/health").json()
        except Exception as e:
            return {"status": "unreachable", "error": str(e)[:200]}

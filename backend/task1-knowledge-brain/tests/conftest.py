import os
import sys

os.environ["ENABLE_SCHEDULER"] = "false"
os.environ["EMBEDDING_PROVIDER"] = "hash"
import pytest  # noqa: E402

from app.ai import LLMResult  # noqa: E402
from app.db import connect  # noqa: E402

ARTICLE_HTML = """<html><head><title>How Refunds Work | BD Support</title></head><body>
<nav>Home Pricing Login</nav><div class="banner">Cyber Monday sale!</div>
<h1 class="post-title heading">How Refunds Work</h1>
<article class="article-body">
<p>Refunds are issued from the Admin area under Finance &gt; Invoices.</p>
<h2>Issuing a refund</h2>
<ol><li>Open Finance &gt; Invoices and select the invoice.</li><li>Click the Refund button and confirm the amount.</li></ol>
<img src="https://cdn.example.com/refund-screen.png" alt="refund screen">
<h2>Partial refunds</h2><p>Partial refunds are supported for Stripe gateways only.</p>
<table><tr><th>Gateway</th><th>Partial</th></tr><tr><td>Stripe</td><td>Yes</td></tr></table>
</article><footer>Copyright</footer></body></html>"""

SITEMAP = """<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://support.example.com/support/home</loc><lastmod>2026-01-01</lastmod></url>
<url><loc>https://support.example.com/support/solutions/articles/111-how-refunds-work</loc><lastmod>2026-01-01</lastmod></url>
<url><loc>https://support.example.com/support/solutions/articles/222-member-search</loc><lastmod>2026-01-02</lastmod></url>
<url><loc>https://support.example.com/support/solutions/articles/222-member-search/</loc><lastmod>2026-01-02</lastmod></url>
</urlset>"""


class FakeLLM:
    """Deterministic stand-in for the model so unit tests never hit the network."""

    def __init__(self, response=None):
        self.response = response
        self.calls = []

    def generate_json(self, system, prompt, **kw):
        self.calls.append(prompt)
        data = self.response(prompt) if callable(self.response) else (self.response or {
            "status": "answered", "answer": "Use Finance > Invoices then click Refund [S1].", "citations": ["S1"], "confidence": 0.9})
        return LLMResult(data, "", "fake", "fake-model", 10, 10, 1, 1, 0.0)


@pytest.fixture
def conn(tmp_path):
    return connect(tmp_path / "kb.db")

"""Chunk store: SQLite FTS5 keyword search, numpy cosine vector search, and hybrid Reciprocal Rank Fusion."""
import json
import re
from dataclasses import dataclass, asdict, field

import numpy as np

from app import embeddings
from app.db import Tx, now, get_meta, set_meta

STOP = set("a an the is are was were be to of and or in on for with how do does i my me can what why when where which it this that "
           "you your we our from at by as if not no yes have has should would could please there their them they".split())


@dataclass
class Hit:
    chunk_id: str
    article_url: str
    title: str
    section: str
    source_type: str
    text: str
    image_refs: list
    score: float = 0.0
    keyword_rank: int | None = None
    vector_rank: int | None = None
    vector_score: float | None = None


@dataclass
class SearchResult:
    hits: list
    mode: str
    warnings: list = field(default_factory=list)
    top_vector_score: float | None = None


class Store:
    def __init__(self, conn):
        self.conn = conn
        self._cache_key = None
        self._ids, self._mat = [], None

    # ---------- writes ----------
    def write_chunks(self, c, chunks, vecs, model):
        for ch, v in zip(chunks, vecs):
            c.execute("INSERT OR REPLACE INTO chunks VALUES(?,?,?,?,?,?,?,?,1,?,?,?)",
                      (ch.id, ch.article_url, ch.title, ch.section, ch.source_type, ch.text, json.dumps(ch.image_refs), ch.ord,
                       np.asarray(v, dtype=np.float32).tobytes(), model, now()))
            c.execute("DELETE FROM chunks_fts WHERE chunk_id=?", (ch.id,))
            c.execute("INSERT INTO chunks_fts(chunk_id,title,section,text) VALUES(?,?,?,?)", (ch.id, ch.title, ch.section, ch.text))

    def delete_article_chunks(self, c, url):
        for (i,) in c.execute("SELECT id FROM chunks WHERE article_url=?", (url,)).fetchall():
            c.execute("DELETE FROM chunks_fts WHERE chunk_id=?", (i,))
        c.execute("DELETE FROM chunks WHERE article_url=?", (url,))

    def index_model(self):
        return get_meta(self.conn, "embedding_model")

    def ensure_index_model(self, model):
        cur = self.index_model()
        if cur is None:
            set_meta(self.conn, "embedding_model", model)
        elif cur != model:
            raise RuntimeError(f"Index uses {cur}; refusing to mix with {model}. Re-index or set EMBEDDING_PROVIDER.")

    # ---------- search ----------
    @staticmethod
    def fts_query(q: str) -> str:
        terms = [t for t in re.findall(r"[a-zA-Z0-9]+", q.lower()) if t not in STOP and len(t) > 1]
        return " OR ".join(f'"{t}"' for t in dict.fromkeys(terms))

    def _row_hit(self, r) -> Hit:
        return Hit(r["id"], r["article_url"], r["title"], r["section"], r["source_type"], r["text"], json.loads(r["image_refs"] or "[]"))

    def keyword_search(self, q: str, k: int = 8) -> list[Hit]:
        fq = self.fts_query(q)
        if not fq:
            return []
        rows = self.conn.execute(
            "SELECT c.*, bm25(chunks_fts, 0.0, 3.0, 2.0, 1.0) AS s FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.chunk_id "
            "WHERE chunks_fts MATCH ? AND c.active=1 ORDER BY s LIMIT ?", (fq, k)).fetchall()
        hits = []
        for i, r in enumerate(rows):
            h = self._row_hit(r)
            h.keyword_rank, h.score = i + 1, -float(r["s"])
            hits.append(h)
        return hits

    def _matrix(self):
        key = self.conn.execute("SELECT count(*), coalesce(max(created_at),'') FROM chunks WHERE active=1").fetchone()
        key = tuple(key)
        if key != self._cache_key:
            rows = self.conn.execute("SELECT id, embedding FROM chunks WHERE active=1 AND embedding IS NOT NULL").fetchall()
            self._ids = [r[0] for r in rows]
            self._mat = np.vstack([np.frombuffer(r[1], dtype=np.float32) for r in rows]) if rows else np.zeros((0, embeddings.DIM), np.float32)
            self._cache_key = key
        return self._ids, self._mat

    def vector_search(self, qvec: np.ndarray, k: int = 8) -> list[Hit]:
        ids, mat = self._matrix()
        if not ids:
            return []
        sims = mat @ qvec.astype(np.float32)
        top = np.argsort(-sims)[:k]
        out = []
        for rank, idx in enumerate(top):
            r = self.conn.execute("SELECT * FROM chunks WHERE id=?", (ids[idx],)).fetchone()
            h = self._row_hit(r)
            h.vector_rank, h.vector_score, h.score = rank + 1, float(sims[idx]), float(sims[idx])
            out.append(h)
        return out

    def embed_query(self, q: str):
        model = self.index_model()
        if not model:
            return None, "index is empty"
        backend = "gemini" if model.startswith("gemini") else "hash"
        try:
            v, m = embeddings.embed([q], task="RETRIEVAL_QUERY", backend=backend)
            return v[0], None
        except Exception as e:
            return None, f"query embedding failed ({e.__class__.__name__}); vector search unavailable"

    def search(self, q: str, mode: str = "hybrid", k: int = 6, rrf_k: int = 60) -> SearchResult:
        warnings = []
        if mode == "keyword":
            return SearchResult(self.keyword_search(q, k), "keyword")
        qvec, err = self.embed_query(q)
        if qvec is None:
            warnings.append(err)
            return SearchResult(self.keyword_search(q, k), "keyword", warnings)
        vec = self.vector_search(qvec, max(k, 12))
        top_v = vec[0].vector_score if vec else None
        if mode == "vector":
            return SearchResult(vec[:k], "vector", warnings, top_v)
        kw = self.keyword_search(q, max(k, 12))
        fused: dict[str, Hit] = {}
        for lst, attr in ((kw, "keyword_rank"), (vec, "vector_rank")):
            for rank, h in enumerate(lst, 1):
                cur = fused.setdefault(h.chunk_id, h)
                setattr(cur, attr, rank)
                if h.vector_score is not None:
                    cur.vector_score = h.vector_score
                cur.score = 0.0
        for h in fused.values():
            h.score = sum(1.0 / (rrf_k + r) for r in (h.keyword_rank, h.vector_rank) if r)
        hits = sorted(fused.values(), key=lambda h: -h.score)[:k]
        return SearchResult(hits, "hybrid", warnings, top_v)


def hit_dict(h: Hit, snippet: int = 400) -> dict:
    d = asdict(h)
    d["text"] = h.text[:snippet]
    return d

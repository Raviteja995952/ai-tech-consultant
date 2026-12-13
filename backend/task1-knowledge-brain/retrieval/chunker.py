"""Heading-aware chunking with overlap and metadata."""
import hashlib
from dataclasses import dataclass, field


@dataclass
class Chunk:
    id: str
    article_url: str
    title: str
    section: str
    source_type: str
    text: str
    image_refs: list = field(default_factory=list)
    ord: int = 0


def _cid(url, ord_, text):
    return hashlib.sha1(f"{url}|{ord_}|{text}".encode()).hexdigest()[:16]


def chunk_article(article, max_chars: int = 1200, overlap_blocks: int = 1, image_notes: dict | None = None) -> list[Chunk]:
    """Split each section into ~max_chars windows; consecutive windows share the last block for overlap.
    image_notes maps image url -> description; each analyzed screenshot also becomes its own chunk."""
    image_notes = image_notes or {}
    chunks, ord_ = [], 0
    for s in article.sections:
        header = f"Article: {article.title}\nSection: {s.heading}\n"
        window, size = [], 0
        refs = [i.url for i in s.images]
        for b in s.blocks:
            if window and size + len(b) > max_chars:
                txt = header + "\n".join(window)
                chunks.append(Chunk(_cid(article.url, ord_, txt), article.url, article.title, s.heading, "article", txt, refs, ord_))
                ord_ += 1
                window = window[-overlap_blocks:] if overlap_blocks else []
                size = sum(len(x) for x in window)
            if len(b) > max_chars:  # very long block: hard split
                for i in range(0, len(b), max_chars - 150):
                    window.append(b[i:i + max_chars])
                size += len(b)
            else:
                window.append(b)
                size += len(b)
        if window:
            txt = header + "\n".join(window)
            chunks.append(Chunk(_cid(article.url, ord_, txt), article.url, article.title, s.heading, "article", txt, refs, ord_))
            ord_ += 1
        for im in s.images:
            note = image_notes.get(im.url)
            if note:
                txt = (f"Screenshot in article: {article.title}\nSection: {s.heading}\n"
                       f"Context: {im.context[:250]}\n{note}")
                chunks.append(Chunk(_cid(article.url, ord_, txt), article.url, article.title, s.heading, "screenshot", txt, [im.url], ord_))
                ord_ += 1
    return chunks

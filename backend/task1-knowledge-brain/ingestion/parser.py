"""Clean article extraction: strips navigation/footer/ads, keeps headings, paragraphs, lists, tables and images."""
import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

NOISE_TAGS = ["script", "style", "nav", "footer", "header", "aside", "form", "iframe", "noscript", "svg", "button"]
NOISE_CLASS = re.compile(r"(banner|promo|advert|cookie|share|vote|feedback|related|breadcrumb|sidebar|countdown|article-footer)", re.I)
BLOCKS = ["h1", "h2", "h3", "h4", "p", "li", "table", "pre", "img", "blockquote"]


@dataclass
class ImageRef:
    url: str
    alt: str
    context: str
    section: str


@dataclass
class Section:
    heading: str
    level: int
    blocks: list = field(default_factory=list)
    images: list = field(default_factory=list)


@dataclass
class ParsedArticle:
    url: str
    title: str
    sections: list
    images: list
    text: str
    content_hash: str
    lastmod: str | None = None


def _clean(t: str) -> str:
    return re.sub(r"\s+", " ", t or "").strip()


def parse_article(html: str, url: str, lastmod: str | None = None) -> ParsedArticle:
    soup = BeautifulSoup(html, "lxml")
    h1 = soup.select_one("h1.post-title") or soup.find("h1")
    title = _clean(h1.get_text()) if h1 else _clean((soup.title.get_text() if soup.title else "").split("|")[0])
    root = soup.select_one("article.article-body") or soup.select_one(".article-body") or soup.find("article") \
        or soup.find("main") or soup.body or soup
    for t in root.find_all(NOISE_TAGS):
        t.decompose()
    for t in root.find_all(class_=NOISE_CLASS):
        if isinstance(t, Tag) and t is not root:
            t.decompose()

    sections = [Section(heading=title or "Overview", level=1)]
    for el in root.find_all(BLOCKS):
        if el.name != "img" and el.find_parent(["table", "pre", "blockquote"]):
            continue  # text already captured by the enclosing block
        if el.name == "p" and el.find_parent("li"):
            continue
        if el.name in ("h1", "h2", "h3", "h4"):
            text = _clean(el.get_text())
            if text and text != title:
                sections.append(Section(heading=text, level=int(el.name[1])))
        elif el.name == "img":
            src = el.get("src") or el.get("data-src") or ""
            if not src or src.startswith("data:"):
                continue
            sec = sections[-1]
            ctx = " ".join(sec.blocks[-2:])[-300:]
            sec.images.append(ImageRef(urljoin(url, src), _clean(el.get("alt", "")), ctx, sec.heading))
        elif el.name == "table":
            rows = [" | ".join(_clean(c.get_text()) for c in tr.find_all(["td", "th"])) for tr in el.find_all("tr")]
            txt = "\n".join(r for r in rows if r.strip(" |"))
            if txt:
                sections[-1].blocks.append(txt)
        elif el.name == "li" and el.find_parent("li"):
            continue
        else:
            txt = _clean(el.get_text(" "))
            if txt:
                sections[-1].blocks.append(("- " if el.name == "li" else "") + txt)

    extracted = sum(len(b) for s in sections for b in s.blocks)
    raw = _clean(root.get_text(" "))
    if extracted < 0.4 * len(raw):  # div-only markup: fall back to line-based text
        lines = [_clean(x) for x in root.get_text("\n").split("\n")]
        sections[0].blocks = [x for x in lines if len(x) > 2]
        for s in sections[1:]:
            s.blocks = []
    sections = [s for s in sections if s.blocks or s.images]
    images, seen = [], set()
    for s in sections:
        for im in s.images:
            if im.url not in seen:
                seen.add(im.url)
                images.append(im)
    text = "\n\n".join(f"## {s.heading}\n" + "\n".join(s.blocks) for s in sections)
    h = hashlib.sha256((text + "\n" + "\n".join(i.url.split("?")[0] for i in images)).encode()).hexdigest()
    return ParsedArticle(url, title, sections, images, text, h, lastmod)

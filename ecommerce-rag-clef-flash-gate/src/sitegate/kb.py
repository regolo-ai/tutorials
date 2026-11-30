"""Sitemap index / XML / website scraper + local ChromaDB PersistentClient vector store."""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import html
import json
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlparse

import chromadb
import httpx

from .regolo import AIClient

CHROMA_DIR = Path("data/chroma_db")
META_FILE = Path("data/kb_meta.json")
COLLECTION_NAME = "autoupdate_agency_sitemap"
BROWSER_UA = "Mozilla/5.0 (compatible; RegoloSiteGateBot/2.0; +https://regolo.ai)"


class _HTMLPageParser(HTMLParser):
    """Extracts title, meta description, h1, internal links, and clean body text (skipping nav/footer/scripts)."""

    SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "header", "iframe", "form"}

    def __init__(self, base_url: str = "") -> None:
        super().__init__()
        self.base_url = base_url
        self._skip_stack: list[str] = []
        self._in_title = False
        self._in_h1 = False
        self.title_parts: list[str] = []
        self.h1_parts: list[str] = []
        self.meta_description: str = ""
        self.parts: list[str] = []
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t in self.SKIP_TAGS:
            self._skip_stack.append(t)
            return
        if t == "title":
            self._in_title = True
        elif t == "h1" and not self.h1_parts:
            self._in_h1 = True
        elif t == "meta":
            name = (attr_map.get("name") or attr_map.get("property") or "").lower()
            if name in ("description", "og:description") and not self.meta_description:
                self.meta_description = attr_map.get("content", "").strip()
        elif t == "a" and self.base_url and attr_map.get("href"):
            href = attr_map["href"].split("#")[0].strip()
            if href and not href.startswith(("mailto:", "tel:", "javascript:")):
                full = urljoin(self.base_url, href)
                if urlparse(full).netloc == urlparse(self.base_url).netloc:
                    self.links.append(full)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._skip_stack and self._skip_stack[-1] == t:
            self._skip_stack.pop()
            return
        if t == "title":
            self._in_title = False
        elif t == "h1":
            self._in_h1 = False
        if not self._skip_stack and t in ("p", "h1", "h2", "h3", "h4", "li", "article", "section", "br", "tr"):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        if self._in_h1:
            self.h1_parts.append(data)
        if not self._skip_stack and not self._in_title:
            self.parts.append(data)


def parse_html_page(raw_html: str, url: str = "") -> dict[str, Any]:
    parser = _HTMLPageParser(base_url=url)
    parser.feed(raw_html)
    title = html.unescape("".join(parser.title_parts)).strip()
    h1 = html.unescape("".join(parser.h1_parts)).strip()
    text = html.unescape("".join(parser.parts))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n\n", text).strip()

    # Fallback if a page puts everything inside <header> or minimal layout
    if len(text) < 80:
        plain = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", raw_html, flags=re.S | re.I)
        plain = re.sub(r"<[^>]+>", " ", plain)
        text = re.sub(r"\s+", " ", html.unescape(plain)).strip()

    clean_title = re.sub(r"\s+", " ", (h1 or title.split("|")[0].split("–")[0].split("—")[0])).strip() or title or url
    full_clean = re.sub(r"\s+", " ", title or clean_title).strip()
    summary = re.sub(r"\s+", " ", parser.meta_description).strip() or (text[:160].rsplit(" ", 1)[0] + "…" if len(text) > 160 else text)
    return {
        "title": clean_title[:110],
        "full_title": full_clean[:140],
        "summary": summary[:200],
        "body": text,
        "links": list(dict.fromkeys(parser.links)),
    }


def split_into_chunks(text: str, chunk_size: int = 850, overlap: int = 120, max_chunks_per_page: int = 8) -> list[str]:
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(text) and len(chunks) < max_chunks_per_page:
        end = min(len(text), start + chunk_size)
        if end < len(text):
            cut = text.rfind(" ", start + chunk_size // 2, end)
            if cut > start:
                end = cut
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return chunks


def parse_sitemap_nodes(xml_text: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Returns (page_urls, child_sitemap_urls) as (loc, lastmod) tuples."""
    cleaned = re.sub(r"^\s*<\?xml-stylesheet[^?]*\?>", "", xml_text.strip())
    root = ET.fromstring(cleaned)
    urls: list[tuple[str, str]] = []
    sitemaps: list[tuple[str, str]] = []

    for elem in root:
        tag = elem.tag.lower()
        loc, lastmod = "", ""
        for child in elem:
            ctag = child.tag.lower()
            if ctag.endswith("loc") and child.text:
                loc = child.text.strip()
            elif ctag.endswith("lastmod") and child.text:
                lastmod = child.text.strip()[:10]
        if not loc:
            continue
        if tag.endswith("sitemap"):
            sitemaps.append((loc, lastmod))
        elif tag.endswith("url"):
            urls.append((loc, lastmod))
    return urls, sitemaps


def _sitemap_priority(url: str) -> int:
    low = url.lower()
    if any(x in low for x in ("author-sitemap", "tag-sitemap", "category-sitemap", "attachment-sitemap")):
        return 90
    if "page-sitemap" in low:
        return 1
    if "case-study" in low or "service" in low or "product" in low:
        return 2
    if "post-sitemap" in low:
        return 3
    return 10


def _infer_category(url: str) -> str:
    path = urlparse(url).path.strip("/").lower()
    if not path:
        return "Home"
    first = path.split("/")[0]
    if "return" in path or "final-sale" in path:
        return "Returns Policy"
    if "shipping" in path or "delivery" in path:
        return "Shipping"
    if "pricing" in path or "promo" in path:
        return "Promotions"
    if "winter-drop" in path or "cortina" in path:
        return "New Drop"
    if "size" in path or "waterproof" in path:
        return "Fit & Tech"
    if "support" in path or "payment" in path or "order" in path:
        return "Support SLA"
    if len(first) <= 18 and "-" not in first:
        return first.replace("_", " ").title()
    return "Page"


async def _fetch_text(http: httpx.AsyncClient, url: str, local_fetcher: Callable[[str], str | None] | None) -> str:
    if local_fetcher:
        local = local_fetcher(url)
        if local is not None:
            return local
    resp = await http.get(url)
    resp.raise_for_status()
    if url.lower().endswith(".gz"):
        return gzip.decompress(resp.content).decode("utf-8", errors="replace")
    return resp.text


@dataclass
class RetrievedChunk:
    url: str
    title: str
    lastmod: str
    text: str
    distance: float


class SitemapKnowledgeBase:
    """Scrapes sitemap_index.xml, sitemap.xml, or any website URL and indexes chunks into ChromaDB."""

    def __init__(self, chroma_dir: Path = CHROMA_DIR, meta_file: Path = META_FILE):
        chroma_dir.mkdir(parents=True, exist_ok=True)
        self._chroma = chromadb.PersistentClient(path=str(chroma_dir))
        self._meta_file = meta_file
        self.meta: dict[str, Any] = self._load_meta()

    def _load_meta(self) -> dict[str, Any]:
        if self._meta_file.exists():
            try:
                return json.loads(self._meta_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def _save_meta(self, meta: dict[str, Any]) -> None:
        self.meta = meta
        self._meta_file.parent.mkdir(parents=True, exist_ok=True)
        self._meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def _collection_name(self, backend_kind: str, embed_model: str) -> str:
        safe = re.sub(r"[^a-zA-Z0-9_-]", "_", f"{backend_kind}_{embed_model}")
        return f"{COLLECTION_NAME}_{safe}"[:60]

    def chunk_count(self, embed_model: str, backend_kind: str = "regolo") -> int:
        try:
            col = self._chroma.get_collection(self._collection_name(backend_kind, embed_model))
            return col.count()
        except Exception:
            return 0

    async def _discover_urls(
        self,
        target_url: str,
        http: httpx.AsyncClient,
        local_fetcher: Callable[[str], str | None] | None,
        max_pages: int,
    ) -> tuple[list[tuple[str, str]], str]:
        """Resolves a sitemap_index.xml, sitemap.xml, or plain website URL into ([(page_url, lastmod)], resolved_source)."""
        raw = await _fetch_text(http, target_url, local_fetcher)
        stripped = raw.lstrip()

        # Case 1: XML sitemap or sitemapindex
        if stripped.startswith("<") and ("<sitemapindex" in stripped[:600] or "<urlset" in stripped[:600]):
            urls, child_sitemaps = parse_sitemap_nodes(raw)
            if child_sitemaps:
                ordered = sorted(child_sitemaps, key=lambda x: _sitemap_priority(x[0]))
                for sm_url, _ in ordered[:4]:
                    if len(urls) >= max_pages * 2:
                        break
                    try:
                        sub_raw = await _fetch_text(http, sm_url, local_fetcher)
                        sub_urls, _ = parse_sitemap_nodes(sub_raw)
                        urls.extend(sub_urls)
                    except Exception:
                        continue
            # Deduplicate preserving order, skip binary assets
            seen: set[str] = set()
            clean_urls: list[tuple[str, str]] = []
            for u, lm in urls:
                if u not in seen and not re.search(r"\.(jpg|jpeg|png|webp|gif|pdf|zip|xml)$", u.lower()):
                    seen.add(u)
                    clean_urls.append((u, lm))
            return clean_urls[:max_pages], target_url

        # Case 2: Plain website URL -> probe standard sitemap paths first, else crawl same-origin links
        parsed = urlparse(target_url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if parsed.path in ("", "/"):
            for candidate in (f"{origin}/sitemap_index.xml", f"{origin}/sitemap.xml"):
                try:
                    cand_raw = await _fetch_text(http, candidate, local_fetcher)
                    if "<sitemapindex" in cand_raw[:600] or "<urlset" in cand_raw[:600]:
                        return await self._discover_urls(candidate, http, local_fetcher, max_pages)
                except Exception:
                    continue

        page_info = parse_html_page(raw, url=target_url)
        found = [(target_url, "live")]
        for lnk in page_info["links"]:
            if len(found) >= max_pages:
                break
            if not re.search(r"\.(jpg|jpeg|png|webp|gif|pdf|zip|css|js)$", lnk.lower()):
                found.append((lnk, "live"))
        return found, target_url

    async def sync_from_sitemap(
        self,
        sitemap_url: str,
        ai: AIClient,
        embed_model: str,
        local_fetcher: Callable[[str], str | None] | None = None,
        max_pages: int = 20,
        skip_if_unchanged: bool = False,
    ) -> dict[str, Any]:
        """Fetch sitemap index / sitemap / website, scrape pages concurrently, batch-embed, and update ChromaDB."""
        t0 = time.perf_counter()
        target = sitemap_url.strip()
        if not target.startswith(("http://", "https://")):
            target = f"https://{target}"

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers={"User-Agent": BROWSER_UA}) as http:
            urls, resolved_source = await self._discover_urls(target, http, local_fetcher, max_pages=max_pages)
            if not urls:
                raise ValueError(f"No indexable web pages found at {target}")

            sem = asyncio.Semaphore(6)

            async def _scrape_one(idx: int, u: str, lm: str) -> tuple[int, str, str, dict[str, Any] | None]:
                async with sem:
                    try:
                        html_body = await _fetch_text(http, u, local_fetcher)
                        return idx, u, lm, parse_html_page(html_body, url=u)
                    except Exception:
                        return idx, u, lm, None

            scraped = await asyncio.gather(*(_scrape_one(i, u, lm) for i, (u, lm) in enumerate(urls)))

        docs_text: list[str] = []
        metadatas: list[dict[str, str]] = []
        ids: list[str] = []
        pages_meta: list[dict[str, Any]] = []

        for idx, url, lastmod, info in sorted(scraped, key=lambda x: x[0]):
            if not info or not info["body"]:
                continue
            page_chunks = split_into_chunks(info["body"])
            if not page_chunks:
                continue
            pages_meta.append(
                {
                    "slug": urlparse(url).path.strip("/") or "home",
                    "url": url,
                    "title": info["title"],
                    "full_title": info["full_title"],
                    "category": _infer_category(url),
                    "lastmod": lastmod or "live",
                    "summary": info["summary"],
                    "chunks": len(page_chunks),
                }
            )
            for c_idx, chunk in enumerate(page_chunks):
                ids.append(f"doc-{idx}-chunk-{c_idx}")
                docs_text.append(f"{info['title']}\n{chunk}"[:2200])
                metadatas.append({"source": url, "title": info["title"], "lastmod": lastmod or "live"})

        if not docs_text:
            raise ValueError(f"Fetched {len(urls)} URLs from {target}, but none contained readable text.")

        content_hash = hashlib.sha256("\n\n".join(docs_text).encode("utf-8")).hexdigest()[:16]
        if (
            skip_if_unchanged
            and self.meta.get("content_hash") == content_hash
            and self.meta.get("sitemap_url") == resolved_source
            and self.chunk_count(embed_model, ai.kind) == len(docs_text)
        ):
            self.meta["synced_at"] = time.time()
            self._save_meta(self.meta)
            return {
                **self.meta,
                "skipped_unchanged": True,
                "embed_tokens": 0,
                "embed_cost_usd": 0.0,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            }

        # Batch embeddings cleanly (24 chunks per call)
        all_vectors: list[list[float]] = []
        total_embed_tokens = 0
        total_embed_cost = 0.0
        batch_size = 24
        for start in range(0, len(docs_text), batch_size):
            batch = docs_text[start : start + batch_size]
            vecs, toks, cost = await ai.embed(batch, model=embed_model)
            all_vectors.extend(vecs)
            total_embed_tokens += toks
            total_embed_cost += cost

        col_name = self._collection_name(ai.kind, embed_model)
        try:
            self._chroma.delete_collection(col_name)
        except Exception:
            pass
        col = self._chroma.get_or_create_collection(name=col_name, metadata={"hnsw:space": "cosine"})
        col.add(ids=ids, documents=docs_text, embeddings=all_vectors, metadatas=metadatas)

        is_builtin = "/store/sitemap.xml" in resolved_source
        host = urlparse(pages_meta[0]["url"]).netloc or urlparse(resolved_source).netloc
        first_page = next((p for p in pages_meta if p["slug"] == "home"), pages_meta[0])
        site_name = "Alpine & Co." if is_builtin else (host.removeprefix("www."))
        site_headline = (
            "Technical mountain shells, down insulation & footwear — synced from sitemap.xml + Google Shopping XML."
            if is_builtin
            else first_page["full_title"]
        )
        site_desc = (
            "1,200 live SKU variants in SQLite ($0 embed cost) + store policies in ChromaDB. Free EU shipping from EUR 120; final_sale clearance items allow 14-day size swaps for EUR 12."
            if is_builtin
            else first_page["summary"]
        )

        meta_record = {
            "sitemap_url": resolved_source,
            "is_builtin_store": is_builtin,
            "site_name": site_name,
            "site_host": host,
            "site_headline": site_headline,
            "site_description": site_desc,
            "pages_indexed": len(pages_meta),
            "chunks_indexed": len(docs_text),
            "embed_model": embed_model,
            "content_hash": content_hash,
            "synced_at": time.time(),
            "pages": pages_meta,
        }
        self._save_meta(meta_record)

        return {
            **meta_record,
            "skipped_unchanged": False,
            "embed_tokens": total_embed_tokens,
            "embed_cost_usd": round(total_embed_cost, 6),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    async def retrieve(self, question: str, ai: AIClient, embed_model: str, top_k: int = 4) -> tuple[list[RetrievedChunk], int, float]:
        col_name = self._collection_name(ai.kind, embed_model)
        try:
            col = self._chroma.get_collection(col_name)
        except Exception:
            return [], 0, 0.0
        count = col.count()
        if count == 0:
            return [], 0, 0.0
        q_vecs, toks, cost = await ai.embed([question], model=embed_model)
        res = col.query(query_embeddings=q_vecs, n_results=min(top_k, count), include=["documents", "metadatas", "distances"])
        out: list[RetrievedChunk] = []
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        for doc, meta, dist in zip(docs, metas, dists):
            m = meta or {}
            out.append(
                RetrievedChunk(
                    url=str(m.get("source", "")),
                    title=str(m.get("title", "")),
                    lastmod=str(m.get("lastmod", "n/a")),
                    text=str(doc),
                    distance=round(float(dist), 4),
                )
            )
        return out, toks, cost

"""Internet search / data-retrieval tools (no API key needed).

  web_search: DuckDuckGo HTML results; falls back to Wikipedia search if DDG returns nothing.
  fetch_url:  download a page and convert the HTML to readable plain text.
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote, urlparse

import httpx

from ..core.schemas import ToolResult
from .gateway import Tool, ToolContext

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0 Safari/537.36"}
_TAG = re.compile(r"<[^>]+>")


def _clean(s: str) -> str:
    return html.unescape(_TAG.sub("", s)).strip()


def _ddg_url(href: str) -> str:
    """DDG wraps links as //duckduckgo.com/l/?uddg=<encoded url>."""
    if "uddg=" in href:
        q = parse_qs(urlparse(href if href.startswith("http") else "https:" + href).query)
        if "uddg" in q:
            return q["uddg"][0]
    return href


def ddg_search(query: str, k: int) -> list[tuple[str, str, str]]:
    r = httpx.post("https://html.duckduckgo.com/html/", data={"q": query}, headers=UA, timeout=20,
                   follow_redirects=True)
    r.raise_for_status()
    titles = re.findall(r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', r.text, re.S)
    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', r.text, re.S)
    out = []
    for i, (href, title) in enumerate(titles[:k]):
        out.append((_clean(title), _ddg_url(href), _clean(snippets[i]) if i < len(snippets) else ""))
    return out


def wiki_search(query: str, k: int) -> list[tuple[str, str, str]]:
    r = httpx.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=20, params={
        "action": "query", "list": "search", "srsearch": query, "format": "json", "srlimit": k})
    r.raise_for_status()
    return [(h["title"], "https://en.wikipedia.org/wiki/" + quote(h["title"].replace(" ", "_")), _clean(h.get("snippet", "")))
            for h in r.json().get("query", {}).get("search", [])]


class WebSearch(Tool):
    name = "web_search"
    description = "Search the internet. Returns a list of results (title | url | snippet). Use fetch_url to read one."
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "max_results": {"type": "integer", "default": 5},
        },
        "required": ["query"],
    }

    def run(self, ctx: ToolContext, query: str, max_results: int = 5) -> ToolResult:
        if not query.strip():
            return ToolResult(ok=False, error="Search query must not be empty.")
        k = max(1, min(int(max_results or 5), 10))
        results, errors = [], []
        for backend in (ddg_search, wiki_search):
            try:
                results = backend(query, k)
            except Exception as e:
                errors.append(f"{backend.__name__}: {e}")
                continue
            if results:
                break
        if not results:
            return ToolResult(ok=False, error="No results. " + "; ".join(errors))
        lines = [f"{i}. {t} | {u} | {s}" for i, (t, u, s) in enumerate(results, 1)]
        return ToolResult(ok=True, output="\n".join(lines))


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "header", "footer", "nav", "form"}
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "tr", "section", "article"}

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.skip = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        if self.skip:
            return
        if tag == "title":
            self._in_title = True
        if tag in self.BLOCK:
            self.parts.append("\n")
        if tag in ("h1", "h2", "h3"):
            self.parts.append("## ")
        if tag == "li":
            self.parts.append("- ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)

    def text(self) -> str:
        t = "".join(self.parts)
        t = re.sub(r"[ \t]+", " ", t)
        t = re.sub(r"\n\s*\n+", "\n\n", t)
        return t.strip()


def html_to_text(page: str) -> tuple[str, str]:
    p = _TextExtractor()
    p.feed(page)
    return p.title.strip(), p.text()


class FetchUrl(Tool):
    name = "fetch_url"
    description = "Download a web page and return its readable text content (truncated)."
    parameters = {
        "type": "object",
        "properties": {"url": {"type": "string"}, "max_chars": {"type": "integer", "default": 8000}},
        "required": ["url"],
    }

    def run(self, ctx: ToolContext, url: str, max_chars: int = 8000) -> ToolResult:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
            return ToolResult(ok=False, error="Only http(s) URLs are allowed.")
        try:
            with httpx.stream("GET", url, headers=UA, timeout=25, follow_redirects=True) as r:
                r.raise_for_status()
                ctype = r.headers.get("content-type", "").lower()
                if not ("html" in ctype or ctype.startswith("text/") or "json" in ctype):
                    return ToolResult(ok=False, error=f"Unsupported content type '{ctype}' (only text/HTML).")
                chunks, size = [], 0
                for chunk in r.iter_bytes():
                    size += len(chunk)
                    if size > 2 * 1024 * 1024:
                        return ToolResult(ok=False, error="Page exceeds the 2 MB download limit.")
                    chunks.append(chunk)
                page = b"".join(chunks).decode(r.encoding or "utf-8", errors="replace")
        except Exception as e:
            return ToolResult(ok=False, error=f"Download failed: {e}")
        if "html" in ctype:
            title, text = html_to_text(page)
            text = f"# {title}\n\n{text}" if title else text
        elif ctype.startswith("text/") or "json" in ctype:
            text = page
        else:
            return ToolResult(ok=False, error=f"Unsupported content type '{ctype}' (only text/HTML).")
        limit = max(500, min(int(max_chars or 8000), 20000))
        if len(text) > limit:
            text = text[:limit] + f"\n...[truncated, {len(text)} chars total]"
        return ToolResult(ok=True, output=f"Source: {url}\n\n{text}")

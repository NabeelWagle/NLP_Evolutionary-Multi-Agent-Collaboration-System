"""Internet search / data-retrieval tools.

  web_search: SerpAPI (Google) when SERPAPI_API_KEY is set, else DuckDuckGo HTML results, with Bing and
              Wikipedia fallbacks. Results are cached per process, and a backend that fails or answers
              slowly is skipped for a while, so one throttled engine does not slow every search.
  fetch_url:  download a page and convert the HTML to readable plain text.
"""
from __future__ import annotations

import base64
import binascii
import html
import os
import re
import threading
import time
from collections import OrderedDict
from html.parser import HTMLParser
from typing import Any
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


def serpapi_search(query: str, k: int) -> list[tuple[str, str, str]]:
    """Google results through SerpAPI (the course-provided search API). Needs SERPAPI_API_KEY."""
    key = os.environ.get("SERPAPI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("SERPAPI_API_KEY is not set")
    r = httpx.get("https://serpapi.com/search.json", timeout=20,
                  params={"engine": "google", "q": query, "num": k, "api_key": key})
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code >= 400 or data.get("error"):
        # the error text never contains the key; keep it short
        raise RuntimeError(f"SerpAPI HTTP {r.status_code}: {str(data.get('error', ''))[:120]}")
    out = []
    for item in (data.get("organic_results") or [])[:k]:
        link = item.get("link") or ""
        if link:
            out.append((item.get("title", ""), link, item.get("snippet", "")))
    return out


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


def _bing_url(href: str) -> str:
    """Decode Bing's base64url-wrapped destination links when present."""
    encoded = parse_qs(urlparse(href).query).get("u", [""])[0]
    if encoded.startswith("a1"):
        payload = encoded[2:]
        try:
            decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return href
        if decoded.startswith(("http://", "https://")):
            return decoded
    return href


class _BingResultParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.results: list[tuple[str, str, str]] = []
        self._current: dict[str, Any] | None = None
        self._depth = 0
        self._in_title = False
        self._in_link = False
        self._in_snippet = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "li" and "b_algo" in (attributes.get("class") or "").split():
            self._current = {"title": [], "url": "", "snippet": []}
            self._depth = 1
            return
        if self._current is None:
            return
        if tag == "li":
            self._depth += 1
        elif tag == "h2":
            self._in_title = True
        elif tag == "a" and self._in_title:
            self._in_link = True
            self._current["url"] = _bing_url(attributes.get("href") or "")
        elif tag == "p" and not self._in_snippet:
            self._in_snippet = True

    def handle_endtag(self, tag: str) -> None:
        if self._current is None:
            return
        if tag == "a":
            self._in_link = False
        elif tag == "h2":
            self._in_title = False
        elif tag == "p":
            self._in_snippet = False
        elif tag == "li":
            self._depth -= 1
            if self._depth == 0:
                title = "".join(self._current["title"]).strip()
                url = self._current["url"]
                snippet = "".join(self._current["snippet"]).strip()
                if title and url:
                    self.results.append((title, url, snippet))
                self._current = None

    def handle_data(self, data: str) -> None:
        if self._current is None:
            return
        if self._in_link:
            self._current["title"].append(data)
        elif self._in_snippet:
            self._current["snippet"].append(data)


def bing_search(query: str, k: int) -> list[tuple[str, str, str]]:
    r = httpx.get("https://www.bing.com/search", params={"q": query}, headers=UA, timeout=20,
                  follow_redirects=True)
    r.raise_for_status()
    parser = _BingResultParser()
    parser.feed(r.text)
    return parser.results[:k]


_CACHE: "OrderedDict[tuple[str, int], list[tuple[str, str, str]]]" = OrderedDict()
_CACHE_MAX = 512
_SKIP_UNTIL: dict[str, float] = {}   # backend name -> time before which it is not tried
_LOCK = threading.Lock()
SLOW_S = 8.0          # a backend slower than this is treated as throttled
SKIP_FOR_S = 120.0    # how long a failed or throttled backend is skipped


def _search_backends() -> tuple:
    return (serpapi_search, ddg_search, bing_search, wiki_search)


def search_with_fallback(query: str, k: int) -> tuple[list[tuple[str, str, str]], list[str]]:
    """Try the backends in order, skipping ones that recently failed or were slow; cache hits are free."""
    key = (" ".join(query.lower().split()), k)
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key], []
    results, errors = [], []
    backends = _search_backends()
    for i, backend in enumerate(backends):
        name = backend.__name__
        last = i == len(backends) - 1
        if not last and _SKIP_UNTIL.get(name, 0) > time.time():
            errors.append(f"{name}: skipped (recently failed or slow)")
            continue
        t0 = time.time()
        try:
            results = backend(query, k)
        except Exception as e:
            errors.append(f"{name}: {e}")
            if not (name == "serpapi_search" and "not set" in str(e)):
                _SKIP_UNTIL[name] = time.time() + SKIP_FOR_S
            continue
        if time.time() - t0 > SLOW_S:
            _SKIP_UNTIL[name] = time.time() + SKIP_FOR_S
        if results:
            break
    if results:
        with _LOCK:
            _CACHE[key] = results
            while len(_CACHE) > _CACHE_MAX:
                _CACHE.popitem(last=False)
    return results, errors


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
        results, errors = search_with_fallback(query, k)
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
    MAX_CHARS = 20000
    description = (f"Download a web page and return its readable text. At most {MAX_CHARS} characters per call; "
                   "for a longer page, call again with `offset` to read the next part.")
    parameters = {
        "type": "object",
        "properties": {
            "url": {"type": "string"},
            "max_chars": {"type": "integer", "default": 8000, "description": f"Characters to return (max {MAX_CHARS})."},
            "offset": {"type": "integer", "default": 0, "description": "Character position to start from."},
        },
        "required": ["url"],
    }

    def run(self, ctx: ToolContext, url: str, max_chars: int = 8000, offset: int = 0) -> ToolResult:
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
        limit = max(500, min(int(max_chars or 8000), self.MAX_CHARS))
        total = len(text)
        start = max(0, int(offset or 0))
        if start >= total > 0:
            return ToolResult(ok=False, error=f"offset {start} is past the end of the page ({total} characters).")
        end = min(total, start + limit)
        part = text[start:end]
        if start or end < total:   # say exactly what was shown and how to get the rest
            note = f"[{'truncated: ' if end < total else ''}characters {start}-{end} of {total}"
            note += f"; read on with offset={end} (at most {self.MAX_CHARS} per call)]" if end < total else "; end of page]"
            part = (part + "\n..." if end < total else part) + "\n" + note
        return ToolResult(ok=True, output=f"Source: {url}\n\n{part}")

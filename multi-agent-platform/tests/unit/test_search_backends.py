"""web_search: SerpAPI first when configured, cached results, and throttled backends are skipped."""
import pytest

from mas_platform.tools import search


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    search._CACHE.clear()
    search._SKIP_UNTIL.clear()
    yield
    search._CACHE.clear()
    search._SKIP_UNTIL.clear()


def _fake(name, results=None, error=None, calls=None, delay=0.0, clock=None):
    def backend(query, k):
        if calls is not None:
            calls.append(name)
        if clock is not None:
            clock[0] += delay
        if error:
            raise RuntimeError(error)
        return list(results or [])
    backend.__name__ = name
    return backend


def test_serpapi_used_first_and_cached(monkeypatch):
    calls = []
    hit = [("T", "https://example.org", "s")]
    monkeypatch.setattr(search, "_search_backends", lambda: (
        _fake("serpapi_search", hit, calls=calls), _fake("ddg_search", calls=calls)))
    assert search.search_with_fallback("HKUST  AI", 5) == (hit, [])
    assert search.search_with_fallback("hkust ai", 5) == (hit, [])   # same query, other spacing/case
    assert calls == ["serpapi_search"]


def test_missing_key_falls_back_without_blacklisting(monkeypatch):
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
    hit = [("T", "https://example.org", "s")]
    monkeypatch.setattr(search, "_search_backends", lambda: (search.serpapi_search, _fake("ddg_search", hit)))
    results, errors = search.search_with_fallback("q", 3)
    assert results == hit and "not set" in errors[0]
    assert "serpapi_search" not in search._SKIP_UNTIL


def test_failed_or_slow_backend_is_skipped_for_a_while(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(search.time, "time", lambda: clock[0])
    calls = []
    hit = [("T", "https://example.org", "s")]
    monkeypatch.setattr(search, "_search_backends", lambda: (
        _fake("serpapi_search", error="quota", calls=calls),
        _fake("ddg_search", hit, calls=calls, delay=search.SLOW_S + 1, clock=clock),
        _fake("bing_search", hit, calls=calls)))
    assert search.search_with_fallback("a", 5)[0] == hit
    assert calls == ["serpapi_search", "ddg_search"]          # ddg answered, but slowly
    calls.clear()
    assert search.search_with_fallback("b", 5)[0] == hit
    assert calls == ["bing_search"]                           # both skipped now
    clock[0] += search.SKIP_FOR_S + 1
    calls.clear()
    search.search_with_fallback("c", 5)
    assert calls[0] == "serpapi_search"                       # retried after the pause


def test_last_backend_is_always_tried(monkeypatch):
    search._SKIP_UNTIL["wiki_search"] = 1e18
    hit = [("W", "https://en.wikipedia.org/wiki/X", "")]
    monkeypatch.setattr(search, "_search_backends", lambda: (_fake("ddg_search", error="down"), _fake("wiki_search", hit)))
    assert search.search_with_fallback("x", 2)[0] == hit


def test_serpapi_parses_organic_results(monkeypatch):
    monkeypatch.setenv("SERPAPI_API_KEY", "test")

    class R:
        status_code = 200
        headers = {"content-type": "application/json; charset=utf-8"}

        def json(self):
            return {"organic_results": [{"title": "A", "link": "https://a.org", "snippet": "x"},
                                        {"title": "no link"}]}
    seen = {}
    monkeypatch.setattr(search.httpx, "get", lambda url, **kw: (seen.update(url=url, **kw), R())[1])
    assert search.serpapi_search("q", 5) == [("A", "https://a.org", "x")]
    assert seen["params"]["q"] == "q" and seen["url"].startswith("https://serpapi.com/")

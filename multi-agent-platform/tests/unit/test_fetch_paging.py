"""fetch_url reads a long page in parts and says how to get the rest (agents used to retry with ever
larger max_chars, which the tool silently capped, until they ran out of steps)."""
import httpx

from test_tools import ctx, dispatch, http_fixture  # noqa: F401  (fixture and helpers of the tool tests)


def _page(monkeypatch, body):
    http_fixture(monkeypatch, lambda req: httpx.Response(200, text=body, headers={"content-type": "text/plain"}))


def test_long_page_is_read_in_parts(ctx, monkeypatch):
    body = "".join(f"{i:05d}" for i in range(9000))          # 45,000 characters
    _page(monkeypatch, body)
    first = dispatch(ctx, "fetch_url", url="https://example.com", max_chars=999999)
    assert first.ok and "characters 0-20000 of 45000" in first.output and "offset=20000" in first.output
    assert body[:20000] in first.output and body[20000:20010] not in first.output
    second = dispatch(ctx, "fetch_url", url="https://example.com", max_chars=999999, offset=40000)
    assert second.ok and body[40000:] in second.output and "end of page" in second.output
    assert "offset=" not in second.output
    past = dispatch(ctx, "fetch_url", url="https://example.com", offset=50000)
    assert not past.ok and "past the end" in past.error


def test_short_page_has_no_paging_note(ctx, monkeypatch):
    _page(monkeypatch, "short page")
    out = dispatch(ctx, "fetch_url", url="https://example.com")
    assert out.ok and out.output.endswith("short page")

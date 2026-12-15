"""Standalone page archives: inline what is safe, drop what is active (P-01, ADR-0043)."""

import base64
import ipaddress
import threading
from collections.abc import Iterator
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import count
from typing import Any

import pytest
from bag.archive import POLICY, build_archive, site, sniff
from bag.config import Settings
from bag.db import connection
from bag.fetch import Blocked, Fetched, HttpStatusError, UrlFetcher
from bag.processors import PROCESSORS
from bag.storage import FileSystemStorage
from bag.worker import Worker
from fastapi.testclient import TestClient
from helpers import GIF, PNG, drain

WOFF2 = b"wOF2" + b"\0" * 60
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"></svg>'


class FakeFetcher(UrlFetcher):
    """Serves a fixed set of URLs; records every request."""

    def __init__(self, pages: dict[str, tuple[bytes, str] | Exception]) -> None:
        super().__init__()
        object.__setattr__(self, "pages", pages)
        object.__setattr__(self, "requests", [])

    def fetch(self, url: str) -> Fetched:
        self.requests.append(url)  # type: ignore[attr-defined]
        found = self.pages.get(url, HttpStatusError(404))  # type: ignore[attr-defined]
        if isinstance(found, Exception):
            raise found
        body, mime = found
        return Fetched(url, 200, mime, "utf-8", body, 0)


def archive(page: str, pages: dict[str, Any] | None = None, **options: Any) -> tuple[str, Any]:
    fetcher = FakeFetcher(pages or {})
    data, stats = build_archive(fetcher, "https://www.example.org/blog/post", page, **options)
    return data.decode(), (stats, fetcher.requests)  # type: ignore[attr-defined]


class Tags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.attributes: list[tuple[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)
        self.attributes += attrs


def parsed(markup: str) -> Tags:
    tags = Tags()
    tags.feed(markup)
    return tags


def test_active_content_is_removed() -> None:
    out, _ = archive(
        "<!doctype html><html lang=de><head><meta charset=iso-8859-1>"
        '<meta http-equiv="refresh" content="0;url=https://evil.example">'
        '<base href="https://evil.example/"><script>alert(1)</script></head>'
        '<body onload="alert(2)"><h1 class="t" onclick=x>Titel</h1>'
        '<iframe src="https://evil.example"><p>fallback</p></iframe>'
        '<object data="x.swf"><embed src="y.swf"></object>'
        '<a href="javascript:alert(3)">böse</a> <a href="/about" target=_self>Über</a>'
        '<a href="data:text/html,<script>alert(4)</script>">data</a>'
        '<form action="https://evil.example/steal"><input name=q formaction="/x"></form>'
        '<svg><a xlink:href="javascript:alert(5)"><text>x</text></a>'
        '<animate attributeName="href" to="javascript:alert(6)"/><use href="#icon"/></svg>'
        "<template><script>alert(7)</script></template><noscript><p>ohne JS</p></noscript>"
        "<video src=v.mp4><track src=t.vtt></video><p title='a\"b'>Text &amp; mehr &#x263A;</p>"
        "</body></html>"
    )
    tags = parsed(out)
    for forbidden in (
        "script",
        "iframe",
        "object",
        "embed",
        "base",
        "template",
        "video",
        "animate",
    ):
        assert forbidden not in tags.tags
    names = {name for name, _ in tags.attributes}
    assert not any(name.startswith("on") for name in names)
    assert "action" not in names and "formaction" not in names
    values = " ".join(value or "" for _, value in tags.attributes)
    assert (
        "javascript:" not in values and "evil.example" not in values and "data:text" not in values
    )
    # Links still lead to the web, in a new tab; fragments stay.
    assert 'href="https://www.example.org/about"' in out and 'target="_blank"' in out
    assert 'href="#icon"' in out
    assert "<p>ohne JS</p>" in out and "fallback" not in out
    assert "Text &amp; mehr &#x263A;" in out and 'title="a&quot;b"' in out
    # The policy is the first thing in the head; the page's own meta tags are gone.
    assert out.startswith('<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">')
    assert f'content="{POLICY}"' in out and "iso-8859-1" not in out and "refresh" not in out


def test_images_styles_and_fonts_are_inlined_by_their_bytes() -> None:
    pages = {
        "https://www.example.org/img/a.png": (PNG, "image/png"),
        "https://www.example.org/img/lazy.gif": (GIF, "image/gif"),
        "https://www.example.org/img/wide.png": (PNG, "image/png"),
        "https://www.example.org/fake.png": (b"<html>not an image</html>", "image/png"),
        "https://static.example.org/site.css": (
            b'@import "more.css" screen;\nbody{background:url(../img/a.png)}'
            b"@font-face{src:url('/f.woff2')}h1{color:red}</style><script>",
            "text/css",
        ),
        "https://static.example.org/more.css": (b".x{background:url(icon.svg)}", "text/css"),
        "https://static.example.org/icon.svg": (SVG, "application/octet-stream"),
        "https://static.example.org/img/a.png": (PNG, "image/png"),
        "https://static.example.org/f.woff2": (WOFF2, "application/octet-stream"),
        "https://www.example.org/not.css": (b"body{}", "text/html"),
    }
    out, (stats, requests) = archive(
        '<head><link rel=stylesheet href="https://static.example.org/site.css">'
        '<link rel=stylesheet href="/not.css"><link rel=preload href="/f.woff2">'
        '<link rel=icon href="/favicon.ico"></head><body>'
        '<img src="../img/a.png" srcset="img/big.png 2x" alt="A">'
        '<img src="data:image/gif;base64,R0lGOD" data-src="/img/lazy.gif">'
        '<img srcset="/img/wide.png 800w, /img/huge.png 1600w">'
        '<img src="/fake.png"><img src="data:text/html;base64,PHNjcmlwdD4=">'
        '<p style="background:url(/img/a.png)">x</p>'
        '<style>.y{background:url("/img/a.png")}</style>'
        "<picture><source srcset=/img/x.webp><img src=/img/a.png></picture></body>",
        pages,
    )
    png = "data:image/png;base64," + base64.b64encode(PNG).decode()
    gif = "data:image/gif;base64," + base64.b64encode(GIF).decode()
    assert f'<img src="{png}" alt="A">' in out
    assert f'<img src="{gif}">' in out
    assert out.count(png) >= 4
    assert "data:font/woff2;base64," in out and "data:image/svg+xml;base64," in out
    assert "@media screen {" in out
    # Bytes decide: HTML posing as PNG, scripts in data URIs and wrong CSS types are out.
    assert '<img src="data:,">' in out and "PHNjcmlwdD4" not in out
    assert "<\\/style><script>" in out and "<script>" not in out.replace("<\\/style><script>", "")
    assert "srcset" not in out and "<source" not in out
    # Each URL is fetched once; same-site (static.example.org) counts as the page's site.
    assert len(requests) == len(set(requests))
    assert stats["foreign"] == 0 and stats["resources"] == len(requests)
    assert "https://www.example.org/img/huge.png" not in requests


def test_scope_and_limits() -> None:
    page = (
        '<img src="https://cdn.other.net/a.png"><img src="/1.png"><img src="/2.png">'
        '<img src="/3.png"><img src="http://10.0.0.1/x.png">'
    )
    pages: dict[str, Any] = {
        "https://cdn.other.net/a.png": (PNG, "image/png"),
        "https://www.example.org/1.png": (PNG, "image/png"),
        "https://www.example.org/2.png": (PNG, "image/png"),
        "https://www.example.org/3.png": (PNG, "image/png"),
        "http://10.0.0.1/x.png": Blocked("private"),
    }
    _, (same, requests) = archive(page, pages)
    assert "https://cdn.other.net/a.png" not in requests
    assert (same["foreign"], same["resources"]) == (2, 3)
    _, (wide, requests) = archive(page, pages, scope="all")
    assert "https://cdn.other.net/a.png" in requests and wide["failed"] == 1
    _, (few, requests) = archive(page, pages, max_resources=2)
    assert few["resources"] == 2 and few["over_limit"] == 1
    _, (small, _) = archive(page, pages, max_bytes=len(PNG) + 1)
    assert small["resource_bytes"] == len(PNG) and small["over_limit"] == 2
    ticks = count(step=40)
    _, (slow, _) = archive(page, pages, clock=lambda: float(next(ticks)))
    assert slow["resources"] == 1 and slow["over_limit"] == 2


def test_sniffing_and_sites() -> None:
    assert sniff(PNG) == "image/png" and sniff(GIF) == "image/gif"
    assert sniff(SVG) == "image/svg+xml" and sniff(WOFF2) == "font/woff2"
    assert sniff(b"<html><svg") is None and sniff(b"%PDF-1.4") is None
    assert site("www.example.org") == site("static.example.org") == "example.org"
    assert site("news.bbc.co.uk") == "bbc.co.uk" != site("evil.co.uk")
    assert site("127.0.0.1") == "127.0.0.1"


def test_broken_markup_never_reopens_active_content() -> None:
    out, _ = archive(
        "<p>1 < 2 <scr<script>ipt>alert(1)</script></p><style>p{}</sty<img src=x onerror=alert(1)>"
    )
    tags = parsed(out)
    assert "script" not in tags.tags and "img" not in tags.tags
    assert "<script" not in out.lower()
    # The unclosed style swallows the rest, and nothing can close it early.
    assert out.endswith("<style>p{}<\\/sty<img src=x onerror=alert(1)></style>")
    assert "<p>1 &lt; 2 ipt>alert(1)</p>" in out


# --- through the worker ----------------------------------------------------------------------

LOOPBACK = ipaddress.ip_address("127.0.0.1")
PAGE = (
    "<html><head><title>Rezept</title><link rel=stylesheet href=/s.css>"
    "<script>track()</script></head><body><h1>Brot</h1><img src=/brot.png alt=Brot>"
    "</body></html>"
)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        routes = {
            "/rezept": (PAGE.encode(), "text/html; charset=utf-8"),
            "/s.css": (b"h1{color:brown}", "text/css"),
            "/brot.png": (PNG, "image/png"),
        }
        body, kind = routes.get(self.path, (b"", "text/plain"))
        self.send_response(200 if self.path in routes else 404)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def server() -> Iterator[str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def archive_rows(settings: Settings, item_id: str) -> list[dict[str, Any]]:
    with connection(settings) as conn:
        return list(
            conn.execute(
                "SELECT role, mime_type, size_bytes FROM blob WHERE item_id = %s "
                "AND role = 'archive'",
                (item_id,),
            ).fetchall()
        )


@pytest.mark.integration
def test_saved_pages_get_an_archive(
    settings: Settings, client: TestClient, headers: dict[str, str], server: str
) -> None:
    fetching = settings.model_copy(update={"fetch_urls": True, "archive_pages": "same-site"})
    storage = FileSystemStorage(settings.storage_path)
    fetcher = UrlFetcher(policy=lambda address: address == LOOPBACK)
    worker = Worker(fetching, storage, {**PROCESSORS, "url_fetch": fetcher})
    item = client.post(
        "/api/v1/capture/url", json={"url": f"{server}/rezept"}, headers=headers
    ).json()["id"]
    drain(worker)

    [row] = archive_rows(settings, item)
    assert row["mime_type"] == "text/html"
    detail = client.get(f"/api/v1/items/{item}", headers=headers).json()
    assert detail["archive"]["resources"] == 2 and detail["archive"]["scope"] == "same-site"
    assert detail["archive"]["size_bytes"] == row["size_bytes"]
    response = client.get(f"/api/v1/items/{item}/archive", headers=headers)
    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith("attachment;")
    assert response.headers["content-security-policy"] == "sandbox"
    assert response.headers["content-type"] == "application/octet-stream"
    body = response.text
    assert "h1{color:brown}" in body and "data:image/png;base64," in body
    assert "track()" not in body and POLICY in body
    # The snapshot stays the page as fetched.
    assert "track()" in client.get(f"/api/v1/items/{item}/snapshot", headers=headers).text

    # A rerun replaces the archive; with archives off, none is made.
    assert client.post(f"/api/v1/items/{item}/reprocess", headers=headers).status_code == 202
    drain(worker)
    assert len(archive_rows(settings, item)) == 1
    off = Worker(
        settings.model_copy(update={"fetch_urls": True, "archive_pages": "off"}),
        storage,
        {**PROCESSORS, "url_fetch": fetcher},
    )
    other = client.post(
        "/api/v1/capture/url", json={"url": f"{server}/rezept?b"}, headers=headers
    ).json()["id"]
    drain(off)
    assert archive_rows(settings, other) == []
    assert client.get(f"/api/v1/items/{other}", headers=headers).json()["archive"] is None
    assert client.get(f"/api/v1/items/{other}/archive", headers=headers).status_code == 404

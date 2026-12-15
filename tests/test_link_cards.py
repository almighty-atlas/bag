"""Local link metadata and field provenance: ADR-0031."""

import ipaddress
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from bag.config import Settings
from bag.db import connection
from bag.fetch import UrlFetcher
from bag.pagemeta import page_metadata
from bag.processors import PROCESSORS
from bag.storage import FileSystemStorage
from bag.worker import Worker
from fastapi.testclient import TestClient
from helpers import drain

BASE = "https://example.org/artikel/42"


def test_open_graph_wins_and_every_field_records_its_origin() -> None:
    page = page_metadata(
        """<html><head><title>Kuchen – Beispiel Blog</title>
        <meta property="og:title" content="Apfelkuchen &amp; Streusel">
        <meta property="og:description" content="Saftig,
           mit Zimt.">
        <meta property="og:site_name" content="Beispiel Blog">
        <meta property="og:type" content="article">
        <meta name="description" content="Nur die Meta-Beschreibung">
        <meta name="author" content="Kim Beispiel">
        <meta property="article:published_time" content="2026-11-30T08:00:00Z">
        <meta property="og:image" content="https://cdn.example.org/bild.jpg">
        <link rel="canonical" href="/artikel/42-apfelkuchen">
        </head><body>Text</body></html>""",
        BASE,
    )
    assert page == {
        "title": "Apfelkuchen & Streusel",
        "description": "Saftig, mit Zimt.",
        "site_name": "Beispiel Blog",
        "page_type": "article",
        "canonical_url": "https://example.org/artikel/42-apfelkuchen",
        "author": "Kim Beispiel",
        "published": "2026-11-30T08:00:00Z",
        "origins": {
            "title": "og:title",
            "description": "og:description",
            "site_name": "og:site_name",
            "page_type": "og:type",
            "canonical_url": "link:canonical",
            "author": "meta:author",
            "published": "article:published_time",
        },
    }
    # Image URLs are never kept: nothing may load them later.
    assert "cdn.example.org" not in json.dumps(page)


def test_json_ld_fills_what_open_graph_lacks_from_graphs_and_lists() -> None:
    ld: dict[str, Any] = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "WebSite", "name": "Rezepte Online", "url": "https://example.org/"},
            {
                "@type": ["Recipe", "Thing"],
                "headline": "Quiche Lorraine",
                "description": "Mit Speck.",
                "author": [{"@type": "Person", "name": "Alex Koch"}],
                "datePublished": "2026-10-01",
                "publisher": {"@type": "Organization", "name": "Rezepte GmbH"},
            },
        ],
    }
    page = page_metadata(
        f"""<title>quiche</title><script type="application/ld+json">{json.dumps(ld)}</script>""",
        BASE,
    )
    # The recipe, not the site node before it, is the page's entity.
    assert page["title"] == "Quiche Lorraine"
    assert page["description"] == "Mit Speck."
    assert page["author"] == "Alex Koch"
    assert page["published"] == "2026-10-01"
    assert page["site_name"] == "Rezepte GmbH"
    assert page["page_type"] == "Recipe"
    # The site's address is not the page's.
    assert "canonical_url" not in page
    assert set(page["origins"].values()) == {"json-ld"}

    # Without a publisher the WebSite node names the site.
    del ld["@graph"][1]["publisher"]
    page = page_metadata(f'<script type="application/ld+json">{json.dumps(ld)}</script>', BASE)
    assert page["site_name"] == "Rezepte Online" and page["title"] == "Quiche Lorraine"


def test_malformed_and_hostile_hints_are_dropped_without_failing() -> None:
    page = page_metadata(
        """<head><title>  Echter   Titel </title>
        <script type="application/ld+json">{not json</script>
        <script type="application/ld+json">[[[[[[[[{"name": "zu tief"}]]]]]]]]</script>
        <link rel="canonical" href="javascript:alert(1)">
        <meta property="og:url" content="https://user:pw@example.org/geheim">
        <meta property="og:description" content="">
        <meta property="og:site_name" content="\x00\x07">
        <meta name="description" content="{long}">
        """.replace("{long}", "Wort " * 1000),
        BASE,
    )
    assert page["title"] == "Echter Titel"
    assert page["origins"]["title"] == "html:title"
    assert "canonical_url" not in page and "site_name" not in page
    assert page["origins"]["description"] == "meta:description"
    assert len(page["description"]) == 1000 and page["description"].endswith("…")
    assert page_metadata("", BASE) == {}
    assert page_metadata("<html><body>nur Text</body></html>", BASE) == {}
    assert page_metadata("<meta property='og:title' content='Kaputt", BASE) == {}


LOOPBACK = ipaddress.ip_address("127.0.0.1")
RICH = b"""<html><head><title>Roh - Seite</title>
<meta property="og:title" content="Sch\xc3\xb6ner Titel">
<meta property="og:description" content="Worum es geht.">
<meta property="og:site_name" content="Testseite">
<link rel="canonical" href="/kanonisch">
</head><body>Seitentext</body></html>"""
BROKEN = b"""<html><head><title>Nur Titel</title>
<script type="application/ld+json">{"name": </script></head><body>Text</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        body = {"/rich": RICH, "/broken": BROKEN}.get(self.path)
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body or b"")


@pytest.fixture
def server() -> Iterator[str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def worker_for(settings: Settings) -> Worker:
    fetching = settings.model_copy(update={"fetch_urls": True, "fetch_timeout_seconds": 2})
    fetcher = UrlFetcher(policy=lambda address: address == LOOPBACK)
    return Worker(
        fetching, FileSystemStorage(settings.storage_path), {**PROCESSORS, "url_fetch": fetcher}
    )


def save(client: TestClient, headers: dict[str, str], url: str) -> str:
    response = client.post("/api/v1/capture/url", json={"url": url}, headers=headers)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


@pytest.mark.integration
def test_a_saved_link_gets_its_card_and_the_title_records_its_source(
    settings: Settings, client: TestClient, headers: dict[str, str], server: str
) -> None:
    worker = worker_for(settings)
    rich = save(client, headers, f"{server}/rich")
    broken = save(client, headers, f"{server}/broken")
    drain(worker, limit=100)

    item = client.get(f"/api/v1/items/{rich}", headers=headers).json()
    assert item["title"] == "Schöner Titel"
    assert item["content"] == f"{server}/rich"  # the original stays as saved
    link = item["link"]
    assert link["description"] == "Worum es geht."
    assert link["site_name"] == "Testseite"
    assert link["canonical_url"] == f"{server}/kanonisch"
    assert link["origins"]["title"] == "og:title" and link["fetched_at"]
    title_source = item["field_sources"]["title"]
    assert title_source["source"] == "url_fetch" and title_source["origin"] == "og:title"
    assert title_source["at"] and title_source["cleared"] is False

    feed = {row["id"]: row for row in client.get("/api/v1/items", headers=headers).json()["items"]}
    assert feed[rich]["link_description"] == "Worum es geht."
    assert feed[rich]["link_site"] == "Testseite"
    hits = client.get("/api/v1/search", params={"q": "Seitentext"}, headers=headers).json()
    assert {row["id"]: row["link_site"] for row in hits["results"]}[rich] == "Testseite"

    # Broken JSON-LD costs nothing: the page title is still used and the item is ready.
    other = client.get(f"/api/v1/items/{broken}", headers=headers).json()
    assert other["title"] == "Nur Titel" and other["processing_status"] == "ready"
    assert other["link"]["origins"] == {"title": "html:title"}
    assert other["field_sources"]["title"]["origin"] == "html:title"

    # Text items have no link card.
    text = client.post("/api/v1/capture/text", json={"content": "Notiz"}, headers=headers).json()
    detail = client.get(f"/api/v1/items/{text['id']}", headers=headers).json()
    assert detail["link"] is None and detail["field_sources"] == {}


@pytest.mark.integration
def test_reprocessing_never_restores_a_title_the_user_cleared_or_changed(
    settings: Settings, client: TestClient, headers: dict[str, str], server: str
) -> None:
    worker = worker_for(settings)
    cleared = save(client, headers, f"{server}/rich")
    changed = save(client, headers, f"{server}/rich")
    untouched = save(client, headers, f"{server}/rich")
    drain(worker, limit=100)

    patch = client.patch(f"/api/v1/items/{cleared}", json={"title": None}, headers=headers)
    assert patch.status_code == 200 and patch.json()["title"] is None
    assert patch.json()["field_sources"]["title"]["source"] == "user"
    assert patch.json()["field_sources"]["title"]["cleared"] is True
    # Title and language in one edit: both markers are kept.
    both = client.patch(
        f"/api/v1/items/{changed}", json={"title": "Mein Titel", "language": "de"}, headers=headers
    )
    assert both.status_code == 200, both.text
    assert both.json()["field_sources"]["title"]["cleared"] is False
    with connection(settings) as conn:
        row = conn.execute("SELECT metadata FROM item WHERE id = %s", (changed,)).fetchone()
    assert row is not None and row["metadata"]["language"]["user"] is True

    with connection(settings) as conn:
        conn.execute("UPDATE item SET title = NULL WHERE id = %s", (untouched,))
    for item in (cleared, changed, untouched):
        response = client.post(f"/api/v1/items/{item}/reprocess", headers=headers)
        assert response.status_code in (200, 202), response.text
    drain(worker, limit=100)

    def title(item: str) -> Any:
        return client.get(f"/api/v1/items/{item}", headers=headers).json()["title"]

    assert title(cleared) is None
    assert title(changed) == "Mein Titel"
    # The language chosen for a link also survives detection on the fetched page.
    assert client.get(f"/api/v1/items/{changed}", headers=headers).json()["language"] == "de"
    # Only a title the user never touched is filled again.
    assert title(untouched) == "Schöner Titel"
    detail = client.get(f"/api/v1/items/{cleared}", headers=headers).json()
    assert detail["field_sources"]["title"]["source"] == "user"
    assert detail["link"]["title"] == "Schöner Titel"  # the hint is still shown as the page's

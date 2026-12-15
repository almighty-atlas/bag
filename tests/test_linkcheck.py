"""Link watcher: saved pages are checked again, rarely and politely (P-02, ADR-0041)."""

import ipaddress
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from bag import linkcheck
from bag.config import Settings
from bag.db import connection
from bag.fetch import Blocked, Fetched, HttpStatusError, UrlFetcher
from bag.linkcheck import Candidate, check, check_links, page_text, similarity
from bag.processing import ProcessorError
from bag.processors import PROCESSORS
from bag.storage import FileSystemStorage
from bag.worker import Worker
from fastapi.testclient import TestClient
from helpers import drain
from test_search_fields import found

LOOPBACK = ipaddress.ip_address("127.0.0.1")
ARTICLE = (
    "<html><head><title>Umzugsliste</title></head><body><h1>Umzug planen</h1>"
    "<p>Kisten packen, Bücher sortieren, Keller räumen und Nachbarn fragen.</p>"
    "<p>Transporter mieten und Halteverbot beantragen.</p></body></html>"
)
REWRITTEN = (
    "<html><body><h1>Neue Startseite</h1><p>Angebote der Woche: Gartenmöbel, Grill und "
    "Sonnenschirme jetzt günstiger.</p></body></html>"
)

# The pages the test server serves; tests change them between checks.
PAGES: dict[str, tuple[int, str]] = {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        status, body = PAGES.get(self.path, (404, "nicht da"))
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def server() -> Iterator[str]:
    PAGES.clear()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def loopback() -> UrlFetcher:
    return UrlFetcher(policy=lambda address: address == LOOPBACK)


# Pure functions -------------------------------------------------------------------------------


def test_similarity_compares_the_words_of_both_texts() -> None:
    assert similarity("Kisten packen, Keller räumen", "Keller räumen. Kisten packen!") == 1.0
    assert similarity("Kisten packen", "Gartenmöbel Grill") == 0.0
    assert similarity("eins zwei drei vier", "eins zwei drei fünf") == 0.6
    # Nothing saved: nothing to compare; saved text but an empty page: fully changed.
    assert similarity(None, "irgendwas") is None
    assert similarity("ab", "ab") is None
    assert similarity("Kisten packen", None) == 0.0


def test_page_text_reads_html_and_plain_text_only() -> None:
    assert page_text(ARTICLE.encode(), "text/html", "utf-8") == (
        "Umzug planen\nKisten packen, Bücher sortieren, Keller räumen und Nachbarn fragen.\n"
        "Transporter mieten und Halteverbot beantragen."
    )
    assert page_text(b"nur Text", "text/plain", None) == "nur Text"
    assert page_text(b"%PDF-1.4", "application/pdf", None) is None


class FakeFetcher(UrlFetcher):
    def __init__(self, outcome: Fetched | Exception) -> None:
        super().__init__()
        object.__setattr__(self, "outcome", outcome)

    def fetch(self, url: str) -> Fetched:
        outcome: Fetched | Exception = self.outcome  # type: ignore[attr-defined]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def candidate(previous: dict[str, Any] | None = None) -> Candidate:
    import uuid

    return Candidate(
        uuid.uuid4(), uuid.uuid4(), "https://example.org/a", "Kisten packen Keller", previous or {}
    )


def page(body: str, url: str = "https://example.org/a") -> Fetched:
    return Fetched(url, 200, "text/html", "utf-8", body.encode(), 0)


def test_one_check_names_what_happened() -> None:
    same = check(FakeFetcher(page("<p>Kisten packen Keller</p>")), candidate())
    assert same["status"] == "ok" and same["similarity"] == 1.0
    assert same["http_status"] == 200 and same["since"] == same["checked_at"]
    assert "final_url" not in same

    moved = check(FakeFetcher(page("<p>Grill</p>", "https://example.org/b")), candidate())
    assert moved["status"] == "changed" and moved["final_url"] == "https://example.org/b"

    gone = check(FakeFetcher(HttpStatusError(410)), candidate())
    assert gone["status"] == "gone" and gone["http_status"] == 410

    blocked = check(FakeFetcher(Blocked("private")), candidate())
    assert blocked["status"] == "skipped"

    pdf = Fetched("https://example.org/a", 200, "application/pdf", None, b"%PDF", 0)
    assert "similarity" not in check(FakeFetcher(pdf), candidate())
    assert check(FakeFetcher(pdf), candidate())["status"] == "ok"


def test_transient_failures_become_unreachable_only_when_they_last() -> None:
    previous: dict[str, Any] = {"status": "ok", "since": "2026-01-01T00:00:00Z"}
    first = check(FakeFetcher(ProcessorError("Fetch timed out")), candidate(previous))
    assert first["status"] == "failing" and first["failures"] == 1
    second = check(FakeFetcher(HttpStatusError(503)), candidate(first))
    assert second["status"] == "failing" and second["failures"] == 2
    assert second["failing_since"] == first["failing_since"] == first["checked_at"]
    # A bot wall (403) is no proof that the page is gone.
    third = check(FakeFetcher(HttpStatusError(403)), candidate(second))
    assert third["status"] == "unreachable" and third["failures"] == 3
    assert third["since"] == first["checked_at"]
    fourth = check(FakeFetcher(ProcessorError("Connection failed")), candidate(third))
    assert fourth["since"] == third["since"] and fourth["failures"] == 4
    # Back online: failures are forgotten, the status starts anew.
    back = check(FakeFetcher(page("<p>Kisten packen Keller</p>")), candidate(fourth))
    assert back["status"] == "ok" and "failures" not in back
    assert back["since"] == back["checked_at"]


# Against a real server and database ------------------------------------------------------------


def capture(client: TestClient, headers: dict[str, str], url: str) -> str:
    response = client.post("/api/v1/capture/url", json={"url": url}, headers=headers)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def age(settings: Settings, *, days: int = 45) -> None:
    """Pretend every saved page was fetched (or last checked) `days` ago."""
    with connection(settings) as conn:
        conn.execute(
            "UPDATE item SET metadata = jsonb_set(metadata, '{url_fetch,fetched_at}', "
            "to_jsonb(to_char((now() - %s * interval '1 day') AT TIME ZONE 'UTC', "
            "'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'))) - 'link_check' WHERE kind = 'url'",
            (days,),
        )


def state(settings: Settings, item_id: str) -> tuple[dict[str, Any] | None, Any]:
    with connection(settings) as conn:
        row = conn.execute(
            "SELECT metadata->'link_check' AS check, updated_at FROM item WHERE id = %s",
            (item_id,),
        ).fetchone()
    assert row is not None
    return row["check"], row["updated_at"]


@pytest.fixture
def watching(settings: Settings) -> Settings:
    return settings.model_copy(
        update={"fetch_urls": True, "fetch_timeout_seconds": 2.0, "link_check_delay_seconds": 0}
    )


@pytest.mark.integration
def test_the_watcher_marks_gone_and_changed_pages(
    watching: Settings, client: TestClient, headers: dict[str, str], server: str
) -> None:
    PAGES.update({"/umzug": (200, ARTICLE), "/liste": (200, ARTICLE), "/ok": (200, ARTICLE)})
    storage = FileSystemStorage(watching.storage_path)
    drain(Worker(watching, storage, {**PROCESSORS, "url_fetch": loopback()}))
    gone = capture(client, headers, f"{server}/umzug")
    changed = capture(client, headers, f"{server}/liste")
    same = capture(client, headers, f"{server}/ok")
    drain(Worker(watching, storage, {**PROCESSORS, "url_fetch": loopback()}))
    _, updated_before = state(watching, gone)

    # Freshly saved pages are not due.
    assert check_links(watching, loopback())["checked"] == 0

    del PAGES["/umzug"]
    PAGES["/liste"] = (200, REWRITTEN)
    age(watching)
    sleeps: list[float] = []
    # All three live on one host: one request per host and run.
    for _ in range(3):
        counts = check_links(watching, loopback(), sleep=sleeps.append)
        assert counts["checked"] == 1
    assert check_links(watching, loopback())["checked"] == 0
    assert sleeps == []

    gone_check, updated_after = state(watching, gone)
    assert gone_check is not None and gone_check["status"] == "gone"
    assert gone_check["http_status"] == 404
    assert updated_after == updated_before
    changed_check, _ = state(watching, changed)
    assert changed_check is not None and changed_check["status"] == "changed"
    assert changed_check["similarity"] < linkcheck.CHANGED_BELOW
    same_check, _ = state(watching, same)
    assert same_check is not None and same_check["status"] == "ok"

    detail = client.get(f"/api/v1/items/{gone}", headers=headers).json()
    assert detail["link_check"]["status"] == "gone"
    assert detail["link_check"]["since"] == detail["link_check"]["checked_at"]
    # The saved version stays: text and snapshot are untouched.
    assert "Halteverbot" in detail["extracted_text"]
    assert client.get(f"/api/v1/items/{gone}/snapshot", headers=headers).status_code == 200

    statuses = {
        row["id"]: row["link_status"]
        for row in client.get("/api/v1/items", headers=headers).json()["items"]
    }
    assert statuses == {gone: "gone", changed: "changed", same: None}
    assert found(client, headers, "ist:offline") == [gone]
    assert found(client, headers, "ist:verändert") == [changed]
    assert set(found(client, headers, "-ist:offline art:link")) == {changed, same}
    assert found(client, headers, "halteverbot ist:offline") == [gone]


@pytest.mark.integration
def test_the_watcher_rests_when_fetching_is_off_and_skips_the_trash(
    watching: Settings, client: TestClient, headers: dict[str, str], server: str
) -> None:
    PAGES["/a"] = (200, ARTICLE)
    storage = FileSystemStorage(watching.storage_path)
    item = capture(client, headers, f"{server}/a")
    trashed = capture(client, headers, f"{server}/a")
    drain(Worker(watching, storage, {**PROCESSORS, "url_fetch": loopback()}))
    assert client.delete(f"/api/v1/items/{trashed}", headers=headers).status_code == 204
    age(watching)

    off = watching.model_copy(update={"fetch_urls": False})
    assert check_links(off, loopback())["checked"] == 0
    assert check_links(watching.model_copy(update={"link_check_days": 0}), loopback()) == {
        "checked": 0,
        **dict.fromkeys(linkcheck.STATUSES, 0),
    }
    assert check_links(watching, loopback())["checked"] == 1
    assert state(watching, item)[0] is not None
    assert state(watching, trashed)[0] is None
    # Checked links wait for the next interval.
    assert check_links(watching, loopback())["checked"] == 0
    # A malformed time (from an import, say) falls back to the capture time.
    with connection(watching) as conn:
        conn.execute(
            "UPDATE item SET metadata = jsonb_set(metadata, '{link_check,checked_at}', '\"bad\"')"
        )
    assert check_links(watching, loopback())["checked"] == 0


@pytest.mark.integration
def test_maintenance_and_the_cli_run_the_watcher(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json

    from bag.cli import main
    from bag.maintenance import MaintenanceLoop

    calls: list[int | None] = []

    def fake(
        settings: Settings, fetcher: object = None, *, limit: int | None = None
    ) -> dict[str, int]:
        calls.append(limit)
        return {"checked": 2, **dict.fromkeys(linkcheck.STATUSES, 0)}

    storage = FileSystemStorage(settings.storage_path)
    monkeypatch.setattr("bag.maintenance.check_links", fake)
    assert MaintenanceLoop(settings, storage).run_once()["links_checked"] == 2

    def broken(
        settings: Settings, fetcher: object = None, *, limit: int | None = None
    ) -> dict[str, int]:
        raise OSError("network down")

    monkeypatch.setattr("bag.maintenance.check_links", broken)
    # A failing watcher never stops purge, gc and fsck.
    result = MaintenanceLoop(settings, storage).run_once()
    assert "links_checked" not in result and "purged" in result

    monkeypatch.setattr("bag.cli.check_links", fake)
    monkeypatch.setattr("sys.argv", ["bag", "check-links", "--limit", "5"])
    main()
    assert json.loads(capsys.readouterr().out)["checked"] == 2
    assert calls[-1] == 5
    monkeypatch.setattr("sys.argv", ["bag", "check-links", "--limit", "0"])
    with pytest.raises(SystemExit) as exited:
        main()
    assert exited.value.code == 1

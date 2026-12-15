"""The search query language and facets: ADR-0038."""

import random
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from bag.config import Settings
from bag.query import parse
from bag.storage import FileSystemStorage
from bag.worker import Worker
from fastapi.testclient import TestClient
from helpers import drain
from test_search_fields import found, patch, search, text, upload
from test_search_followups import url

BERLIN = ZoneInfo("Europe/Berlin")


def names(q: str, tz: str | None = None) -> list[tuple[str, str, bool]]:
    return [(f.name, f.value, f.negated) for f in parse(q, tz).filters]


def test_keys_values_and_negation_are_understood() -> None:
    parsed = parse('steuer art:pdf Tag:"Büro 2026" -site:www.Elster.de ist:gemerkt hat:notiz')
    assert parsed.text == "steuer"
    assert [(f.name, f.value, f.negated) for f in parsed.filters] == [
        ("mime", "application/pdf", False),
        ("tag", "Büro 2026", False),
        ("site", "elster.de", True),
        ("is", "pinned", False),
        ("has", "note", False),
    ]
    assert [f.token for f in parsed.filters][1:3] == ['Tag:"Büro 2026"', "-site:www.Elster.de"]
    # English and German keys mean the same.
    assert names("kind:link is:pinned has:tag collection:x") == names(
        "art:link ist:gemerkt hat:tag sammlung:x"
    )
    assert names("art:bild art:dokument art:datei art:text") == [
        ("kind", "image", False),
        ("kind", "document", False),
        ("kind", "file", False),
        ("kind", "text", False),
    ]


def test_anything_not_understood_stays_text() -> None:
    for q in (
        "https://example.org/a:b",
        "C:\\pfad\\datei",
        "art:unbekannt",
        "farbe:rot",
        "vor:gestern",
        "nach:2026-13",
        "jahr:2026-02-30",
        "site:exa_mple.org",
        "ist:gelesen",
        "tag:",
        'tag:"',
        "12:30 Termin",
        '"art:pdf"',
    ):
        parsed = parse(q)
        assert parsed.filters == [], q
        assert parsed.text.split() == q.split(), q


def test_dates_are_periods_in_the_given_time_zone() -> None:
    (after,) = parse("nach:2026-03", "Europe/Berlin").filters
    assert after.start == datetime(2026, 3, 1, tzinfo=BERLIN)
    (before,) = parse("vor:2026", "Europe/Berlin").filters
    assert before.end == datetime(2026, 1, 1, tzinfo=BERLIN)
    (day,) = parse("jahr:2025-12-31").filters
    assert (day.start, day.end) == (
        datetime(2025, 12, 31, tzinfo=ZoneInfo("UTC")),
        datetime(2026, 1, 1, tzinfo=ZoneInfo("UTC")),
    )
    (december,) = parse("jahr:2025-12").filters
    assert december.end == datetime(2026, 1, 1, tzinfo=ZoneInfo("UTC"))
    # An unknown zone falls back to UTC rather than failing.
    (fallback,) = parse("nach:2026", "Mars/Olympus").filters
    assert fallback.start == datetime(2026, 1, 1, tzinfo=ZoneInfo("UTC"))


def test_parsing_never_fails_on_any_input() -> None:
    alphabet = 'ab:-" \t\n\\%_\x00äß€🙂0129.:/arttagvornachsiteistjahr'
    chooser = random.Random(38)
    for _ in range(3000):
        q = "".join(chooser.choice(alphabet) for _ in range(chooser.randint(0, 40)))
        parsed = parse(q, chooser.choice([None, "Europe/Berlin", "../etc", ""]))
        assert isinstance(parsed.text, str)
        for f in parsed.filters:
            assert f.token in q
    assert len(parse(" ".join(["art:pdf"] * 50)).filters) == 20


@pytest.mark.integration
def test_filters_narrow_a_text_search(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    old = text(client, headers, "Steuer alt", captured_at="2024-06-01T12:00:00Z")
    new = text(client, headers, "Steuer neu", captured_at="2026-02-01T12:00:00Z", user_note="x")
    pdf = upload(client, headers, "steuer-bescheid.pdf")
    link = url(client, headers, "https://www.elster.de/steuer")
    sub = url(client, headers, "https://portal.elster.de/steuer/2026")
    other = url(client, headers, "https://notelster.de/steuer")
    patch(client, headers, new, tags=["Büro 2026"])
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))
    response = client.put(f"/api/v1/items/{old}/pin", headers=headers)
    assert response.status_code == 200

    assert found(client, headers, "steuer art:pdf") == [pdf]
    assert set(found(client, headers, "steuer -art:pdf")) == {old, new, link, sub, other}
    assert found(client, headers, "steuer art:text vor:2025") == [old]
    assert found(client, headers, "steuer art:text nach:2025-06") == [new]
    assert found(client, headers, "steuer art:text jahr:2026") == [new]
    assert set(found(client, headers, "steuer site:elster.de")) == {link, sub}
    assert found(client, headers, 'steuer tag:"büro 2026"') == [new]
    assert found(client, headers, "steuer ist:gemerkt") == [old]
    assert found(client, headers, "steuer hat:notiz") == [new]
    assert set(found(client, headers, "steuer -hat:tag art:text")) == {old}
    page = search(client, headers, "steuer art:pdf -site:x.org")
    assert page["text"] == "steuer"
    assert [(f["name"], f["value"], f["negated"]) for f in page["filters"]] == [
        ("mime", "application/pdf", False),
        ("site", "x.org", True),
    ]


@pytest.mark.integration
def test_filters_alone_list_newest_first_and_page(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    items = [text(client, headers, f"Notiz {n}") for n in range(5)]
    url(client, headers, "https://example.org/")
    first = search(client, headers, "art:text", limit=3)
    assert [row["id"] for row in first["results"]] == items[::-1][:3]
    assert {row["rank"] for row in first["results"]} == {0}
    assert first["text"] == "" and first["next_offset"] == 3
    rest = search(client, headers, "art:text", limit=3, offset=3)
    assert [row["id"] for row in rest["results"]] == items[::-1][3:]
    assert rest["next_offset"] is None


@pytest.mark.integration
def test_dates_follow_the_time_zone(client: TestClient, headers: dict[str, str]) -> None:
    # 23:30 UTC on New Year's Eve is already the new year in Berlin.
    item = text(client, headers, "Silvester", captured_at="2025-12-31T23:30:00Z")
    assert found(client, headers, "jahr:2026") == []
    assert found(client, headers, "jahr:2026", tz="Europe/Berlin") == [item]
    assert found(client, headers, "nach:2026-01-01", tz="Europe/Berlin") == [item]
    assert (
        client.get(
            "/api/v1/search", params={"q": "x", "tz": "../../etc"}, headers=headers
        ).status_code
        == 422
    )


@pytest.mark.integration
def test_hostile_queries_never_fail(client: TestClient, headers: dict[str, str]) -> None:
    text(client, headers, "Inhalt")
    for q in (
        "tag:'; DROP TABLE item; --",
        'site:"%" art:pdf',
        "-",
        "art:pdf -",
        '"""',
        "vor:9999",
        "nach:1900",
        "-tag:a -tag:b -sammlung:c -hat:link -ist:gemerkt",
        "\\ art:text",
    ):
        for path in ("/api/v1/search", "/api/v1/search/facets"):
            response = client.get(path, params={"q": q}, headers=headers)
            assert response.status_code == 200, (q, response.text)


def facets(client: TestClient, headers: dict[str, str], q: str, **params: Any) -> dict[str, Any]:
    response = client.get("/api/v1/search/facets", params={"q": q, **params}, headers=headers)
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def counts(facet: list[dict[str, Any]]) -> dict[str, int]:
    return {entry["value"]: entry["count"] for entry in facet}


@pytest.mark.integration
def test_facets_count_the_hits(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    first = text(client, headers, "Urlaub Lissabon", captured_at="2025-05-01T10:00:00Z")
    second = text(client, headers, "Urlaub Porto", captured_at="2026-05-01T10:00:00Z")
    upload(client, headers, "urlaub-tickets.pdf")
    url(client, headers, "https://www.reiseblog.de/urlaub")
    url(client, headers, "https://reiseblog.de/urlaubsplanung")
    text(client, headers, "Einkaufsliste")
    patch(client, headers, first, tags=["Reise", "Portugal"])
    patch(client, headers, second, tags=["Portugal"])
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))
    year = str(datetime.now(UTC).year)

    result = facets(client, headers, "urlaub")
    # The prefix hit 'urlaubsplanung' counts too; the shopping list does not.
    assert result["total"] == 5 and result["capped"] is False
    assert counts(result["kind"]) == {"text": 2, "link": 2, "dokument": 1, "pdf": 1}
    expected = {"2025": 1, "2026": 1}
    expected[year] = expected.get(year, 0) + 3
    assert counts(result["year"]) == expected
    assert [entry["value"] for entry in result["year"]] == sorted(expected, reverse=True)
    assert result["tag"][0] == {"value": "Portugal", "count": 2, "token": "tag:Portugal"}
    assert counts(result["site"]) == {"reiseblog.de": 2}
    assert result["site"][0]["token"] == "site:reiseblog.de"
    kinds = {entry["value"]: entry["token"] for entry in result["kind"]}
    assert kinds["pdf"] == "art:pdf" and kinds["link"] == "art:link"

    # Filters narrow the facets, and the tokens narrow the search the same way.
    narrowed = facets(client, headers, "urlaub tag:Portugal")
    assert narrowed["total"] == 2
    assert counts(narrowed["tag"]) == {"Portugal": 2, "Reise": 1}
    assert len(found(client, headers, "urlaub tag:Portugal")) == 2
    assert facets(client, headers, "nichtsdergleichen")["total"] == 0
    assert facets(client, headers, "art:link")["total"] == 2
    assert facets(client, headers, "!!")["total"] == 0


@pytest.mark.integration
def test_facets_quote_names_with_spaces(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    item = text(client, headers, "Wohnung")
    patch(client, headers, item, tags=["Umzug 2026"])
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))
    (tag,) = facets(client, headers, "wohnung")["tag"]
    assert tag["token"] == 'tag:"Umzug 2026"'
    assert found(client, headers, f"wohnung {tag['token']}") == [item]


@pytest.mark.integration
def test_facets_are_owner_scoped(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    from test_search_fields import add_user

    text(client, headers, "Geheim")
    other = add_user(settings, "fremd")
    assert facets(client, other, "geheim")["total"] == 0
    assert facets(client, other, "art:text")["total"] == 0

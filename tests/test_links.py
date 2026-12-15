"""Neutral item links: ADR-0030, migration 0010_neutral_links."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest
from bag.cli import migration_config
from bag.config import Settings
from bag.db import connection
from bag.export import export_bag
from bag.ids import uuid7
from bag.importer import import_bag
from bag.maintenance import purge_items
from bag.sessions import set_password
from bag.storage import FileSystemStorage
from fastapi.testclient import TestClient
from helpers import downgrade, upgrade
from test_search_fields import add_user, text

pytestmark = pytest.mark.integration

MISSING = "01a1fb3e-59c5-71f6-aa43-69157f98da25"


def links(client: TestClient, headers: dict[str, str], item: str, **params: object) -> list[str]:
    response = client.get(f"/api/v1/items/{item}/links", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return [row["id"] for row in response.json()["items"]]


def link(client: TestClient, headers: dict[str, str], item: str, other: str) -> int:
    response = client.put(f"/api/v1/items/{item}/links/{other}", headers=headers)
    assert response.status_code in (200, 201), response.text
    assert response.json()["id"] == other
    assert response.json()["linked_at"]
    status: int = response.status_code
    return status


def unlink(client: TestClient, headers: dict[str, str], item: str, other: str) -> None:
    response = client.delete(f"/api/v1/items/{item}/links/{other}", headers=headers)
    assert response.status_code == 204, response.text


def relation_rows(settings: Settings) -> list[tuple[str, str, str]]:
    with connection(settings) as conn:
        rows = conn.execute(
            "SELECT source_item_id, target_item_id, relation_type FROM relation ORDER BY id"
        ).fetchall()
    return [(str(r["source_item_id"]), str(r["target_item_id"]), r["relation_type"]) for r in rows]


def test_a_link_is_symmetric_stored_once_and_unlinking_keeps_both_items(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    a, b, c = (text(client, headers, f"Eintrag {n}") for n in "abc")
    assert links(client, headers, a) == []
    assert link(client, headers, a, b) == 201
    # The same link from either side is the existing one.
    assert link(client, headers, a, b) == 200
    assert link(client, headers, b, a) == 200
    assert relation_rows(settings) == [(min(a, b), max(a, b), "related_to")]
    link(client, headers, c, a)
    assert links(client, headers, a) == [c, b]
    assert links(client, headers, b) == [a]
    assert links(client, headers, c) == [a]
    # The linked item comes as a summary, like in the feed.
    row = client.get(f"/api/v1/items/{b}/links", headers=headers).json()["items"][0]
    assert row["excerpt"] == "Eintrag a" and row["kind"] == "text"

    before = client.get(f"/api/v1/items/{a}", headers=headers).json()
    unlink(client, headers, b, a)
    unlink(client, headers, b, a)  # idempotent
    assert links(client, headers, a) == [c]
    assert links(client, headers, b) == []
    after = client.get(f"/api/v1/items/{a}", headers=headers).json()
    assert after == before
    assert client.get(f"/api/v1/items/{b}", headers=headers).status_code == 200
    # Linking again is a new link (the undo of an unlink).
    assert link(client, headers, a, b) == 201
    assert links(client, headers, a) == [b, c]


def test_self_links_unknown_and_foreign_items_are_refused(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    a = text(client, headers, "Eigenes")
    response = client.put(f"/api/v1/items/{a}/links/{a}", headers=headers)
    assert response.status_code == 422
    assert "itself" in response.json()["detail"]
    assert client.delete(f"/api/v1/items/{a}/links/{a}", headers=headers).status_code == 422
    for method in ("put", "delete"):
        for path in (f"/api/v1/items/{a}/links/{MISSING}", f"/api/v1/items/{MISSING}/links/{a}"):
            assert client.request(method, path, headers=headers).status_code == 404
    assert client.get(f"/api/v1/items/{MISSING}/links", headers=headers).status_code == 404
    assert client.put(f"/api/v1/items/{a}/links/not-a-uuid", headers=headers).status_code == 422

    other = add_user(settings, "other")
    foreign = text(client, other, "Fremdes")
    for method in ("put", "delete"):
        for path in (f"/api/v1/items/{a}/links/{foreign}", f"/api/v1/items/{foreign}/links/{a}"):
            assert client.request(method, path, headers=headers).status_code == 404
            assert client.request(method, path, headers=other).status_code == 404
    assert client.get(f"/api/v1/items/{a}/links", headers=other).status_code == 404
    assert relation_rows(settings) == []


def test_the_database_refuses_self_links_and_reverse_order_pairs(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    a, b = sorted(text(client, headers, f"Paar {n}") for n in "ab")
    insert = (
        "INSERT INTO relation (id, owner_id, source_item_id, target_item_id, relation_type, "
        "created_by) SELECT %s, owner_id, %s, %s, %s, 'user' FROM item WHERE id = %s"
    )
    for source, target, kind in ((b, a, "related_to"), (a, a, "related_to"), (a, a, "references")):
        with pytest.raises(psycopg.errors.CheckViolation), connection(settings) as conn:
            conn.execute(insert, (uuid7(), source, target, kind, a))
    # Directional types keep their direction.
    with connection(settings) as conn:
        conn.execute(insert, (uuid7(), b, a, "references", a))
    assert relation_rows(settings) == [(b, a, "references")]
    # Only related_to rows are links.
    assert links(client, headers, a) == []


def test_concurrent_links_of_one_pair_store_one_row(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    a, b = (text(client, headers, f"Gleichzeitig {n}") for n in "ab")
    pairs = [(a, b), (b, a)] * 8
    with ThreadPoolExecutor(max_workers=8) as pool:
        codes = list(
            pool.map(
                lambda pair: (
                    client.put(
                        f"/api/v1/items/{pair[0]}/links/{pair[1]}", headers=headers
                    ).status_code
                ),
                pairs,
            )
        )
    assert sorted(codes) == [200] * 15 + [201]
    assert len(relation_rows(settings)) == 1


def test_trash_hides_links_restore_brings_them_back_and_purge_removes_them(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    a, b, c = (text(client, headers, f"Papierkorb {n}") for n in "abc")
    link(client, headers, a, b)
    link(client, headers, a, c)
    assert client.delete(f"/api/v1/items/{b}", headers=headers).status_code == 204
    assert links(client, headers, a) == [c]
    # A trashed item can be neither linked nor unlinked, and its links are not listed.
    assert client.put(f"/api/v1/items/{c}/links/{b}", headers=headers).status_code == 404
    assert client.delete(f"/api/v1/items/{a}/links/{b}", headers=headers).status_code == 404
    assert client.get(f"/api/v1/items/{b}/links", headers=headers).status_code == 404
    assert client.post(f"/api/v1/items/{b}/restore", headers=headers).status_code == 200
    assert links(client, headers, a) == [c, b]
    assert links(client, headers, b) == [a]

    client.delete(f"/api/v1/items/{b}", headers=headers)
    with connection(settings) as conn:
        conn.execute("UPDATE item SET deleted_at = now() - interval '400 days' WHERE id = %s", (b,))
    purge_items(settings)
    assert links(client, headers, a) == [c]
    assert len(relation_rows(settings)) == 1


def test_links_are_paged(settings: Settings, client: TestClient, headers: dict[str, str]) -> None:
    hub = text(client, headers, "Mitte")
    spokes = [text(client, headers, f"Speiche {n}") for n in range(5)]
    for spoke in spokes:
        link(client, headers, hub, spoke)
    page = client.get(f"/api/v1/items/{hub}/links", params={"limit": 2}, headers=headers).json()
    assert [row["id"] for row in page["items"]] == spokes[::-1][:2]
    assert page["next_offset"] == 2
    assert links(client, headers, hub, limit=2, offset=4) == [spokes[0]]
    for bad in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        response = client.get(f"/api/v1/items/{hub}/links", params=bad, headers=headers)
        assert response.status_code == 422


def test_web_session_needs_csrf_to_link(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    a, b = (text(client, headers, f"Browser {n}") for n in "ab")
    set_password(settings, "atlas", "korrekt-pferd-batterie-heftklammer", None)
    body = {"username": "atlas", "password": "korrekt-pferd-batterie-heftklammer"}
    csrf = {"X-Bag-Csrf": "1"}
    assert client.post("/api/v1/session", json=body, headers=csrf).status_code == 200
    assert client.put(f"/api/v1/items/{a}/links/{b}").status_code == 403
    assert client.put(f"/api/v1/items/{a}/links/{b}", headers=csrf).status_code == 201
    assert [row["id"] for row in client.get(f"/api/v1/items/{b}/links").json()["items"]] == [a]
    assert client.delete(f"/api/v1/items/{a}/links/{b}").status_code == 403
    assert client.delete(f"/api/v1/items/{a}/links/{b}", headers=csrf).status_code == 204


def test_import_normalizes_links_from_older_exports(
    settings: Settings, client: TestClient, headers: dict[str, str], tmp_path: Path
) -> None:
    storage = FileSystemStorage(settings.storage_path)
    a, b, c = sorted(text(client, headers, f"Export {n}") for n in "abc")
    link(client, headers, a, b)
    target = tmp_path / "export"
    export_bag(settings, storage, target)
    rows = [json.loads(line) for line in (target / "relations.jsonl").read_text().splitlines()]
    assert [(r["source_item_id"], r["target_item_id"]) for r in rows] == [(a, b)]

    # An older export may hold a pair in both orders, a reversed pair and a self-link.
    template = rows[0]
    extra = [
        {**template, "id": str(uuid7()), "source_item_id": b, "target_item_id": a},
        {**template, "id": str(uuid7()), "source_item_id": c, "target_item_id": a},
        {**template, "id": str(uuid7()), "source_item_id": c, "target_item_id": c},
    ]
    (target / "relations.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows + extra))
    with connection(settings) as conn:
        for table in ("job", "processing_run", "relation", "blob", "item"):
            conn.execute(f"DELETE FROM {table}")
    import_bag(settings, storage, target)
    assert sorted(relation_rows(settings)) == [(a, b, "related_to"), (a, c, "related_to")]
    # Both links carry the exported time; equal times list the larger id first.
    assert links(client, headers, a) == [c, b]
    assert links(client, headers, c) == [a]


def test_migration_0010_normalizes_existing_links_and_round_trips(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    config = migration_config()
    a, b, c = sorted(text(client, headers, f"Alt {n}") for n in "abc")
    downgrade(settings, config, "0009_fold_text")
    try:
        insert = (
            "INSERT INTO relation (id, owner_id, source_item_id, target_item_id, relation_type, "
            "created_by, created_at) SELECT %s, owner_id, %s, %s, %s, 'user', "
            "now() - make_interval(secs => %s) FROM item WHERE id = %s"
        )
        with connection(settings) as conn:
            conn.execute(insert, (uuid7(), b, a, "related_to", 30, a))  # older, reversed
            conn.execute(insert, (uuid7(), a, b, "related_to", 10, a))  # newer duplicate
            conn.execute(insert, (uuid7(), c, a, "related_to", 5, a))  # reversed only
            conn.execute(insert, (uuid7(), c, c, "related_to", 5, a))  # self-link
            conn.execute(insert, (uuid7(), c, b, "duplicate_of", 5, a))  # keeps direction
    finally:
        upgrade(settings, config)
    assert sorted(relation_rows(settings)) == sorted(
        [(a, b, "related_to"), (a, c, "related_to"), (c, b, "duplicate_of")]
    )
    with connection(settings) as conn:
        kept = conn.execute(
            "SELECT created_at < now() - interval '20 seconds' AS old FROM relation "
            "WHERE source_item_id = %s AND target_item_id = %s",
            (a, b),
        ).fetchone()
    assert kept == {"old": True}
    assert links(client, headers, a) == [c, b]

    downgrade(settings, config, "0009_fold_text")
    try:
        # The downgrade keeps the links and only drops the constraints.
        assert len(relation_rows(settings)) == 3
    finally:
        upgrade(settings, config)
    assert links(client, headers, b) == [a]

"""Saved searches: ADR-0038, migration 0012_saved_searches."""

import json
import shutil
from pathlib import Path

import pytest
from alembic import command
from bag.cli import migration_config
from bag.config import Settings
from bag.db import connection
from bag.export import ExportError, export_bag
from bag.importer import import_bag
from bag.storage import FileSystemStorage
from fastapi.testclient import TestClient
from test_search_fields import add_user
from test_token_scopes import bearer

pytestmark = pytest.mark.integration


def save(client: TestClient, headers: dict[str, str], name: str, query: str) -> dict[str, str]:
    response = client.post("/api/v1/searches", json={"name": name, "query": query}, headers=headers)
    assert response.status_code == 201, response.text
    result: dict[str, str] = response.json()
    return result


def listed(client: TestClient, headers: dict[str, str]) -> list[tuple[str, str]]:
    response = client.get("/api/v1/searches", headers=headers)
    assert response.status_code == 200, response.text
    return [(row["name"], row["query"]) for row in response.json()]


def test_saved_searches_are_created_listed_changed_and_deleted(
    client: TestClient, headers: dict[str, str]
) -> None:
    assert listed(client, headers) == []
    steuer = save(client, headers, "  Steuer 2025 ", " steuer jahr:2025 art:pdf ")
    assert (steuer["name"], steuer["query"]) == ("Steuer 2025", "steuer jahr:2025 art:pdf")
    save(client, headers, "anleitungen", "anleitung hat:notiz")
    assert listed(client, headers) == [
        ("anleitungen", "anleitung hat:notiz"),
        ("Steuer 2025", "steuer jahr:2025 art:pdf"),
    ]
    # A name is unique per owner, also on rename.
    duplicate = client.post(
        "/api/v1/searches", json={"name": "Steuer 2025", "query": "x"}, headers=headers
    )
    assert duplicate.status_code == 409
    renamed = client.patch(
        f"/api/v1/searches/{steuer['id']}", json={"name": "anleitungen"}, headers=headers
    )
    assert renamed.status_code == 409
    changed = client.patch(
        f"/api/v1/searches/{steuer['id']}", json={"query": "steuer jahr:2026"}, headers=headers
    )
    assert changed.status_code == 200 and changed.json()["name"] == "Steuer 2025"
    assert changed.json()["query"] == "steuer jahr:2026"
    assert client.delete(f"/api/v1/searches/{steuer['id']}", headers=headers).status_code == 204
    assert client.delete(f"/api/v1/searches/{steuer['id']}", headers=headers).status_code == 404
    assert listed(client, headers) == [("anleitungen", "anleitung hat:notiz")]


@pytest.mark.parametrize(
    "body",
    [
        {"name": "", "query": "x"},
        {"name": "x", "query": "   "},
        {"name": "x" * 101, "query": "x"},
        {"name": "x", "query": "x" * 501},
        {"name": "a\nb", "query": "x"},
        {"name": "x", "query": "a\x00b"},
        {"name": "x", "query": "x", "owner_id": "y"},
    ],
)
def test_invalid_saved_searches_are_refused(
    client: TestClient, headers: dict[str, str], body: dict[str, str]
) -> None:
    assert client.post("/api/v1/searches", json=body, headers=headers).status_code == 422


def test_saved_searches_belong_to_their_owner(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    mine = save(client, headers, "Meins", "geheim")
    other = add_user(settings, "fremd")
    assert listed(client, other) == []
    assert client.delete(f"/api/v1/searches/{mine['id']}", headers=other).status_code == 404
    patched = client.patch(f"/api/v1/searches/{mine['id']}", json={"name": "x"}, headers=other)
    assert patched.status_code == 404
    # The same name is free for another owner.
    save(client, other, "Meins", "anders")
    assert listed(client, headers) == [("Meins", "geheim")]


def test_saved_searches_follow_token_scopes(
    settings: Settings, client: TestClient, token: str
) -> None:
    reader = bearer(settings, "read")
    capture = bearer(settings, "capture")
    assert client.get("/api/v1/searches", headers=reader).status_code == 200
    assert client.get("/api/v1/searches", headers=capture).status_code == 403
    body = {"name": "n", "query": "q"}
    assert client.post("/api/v1/searches", json=body, headers=reader).status_code == 403


def test_old_exports_without_saved_searches_still_import(
    settings: Settings, client: TestClient, headers: dict[str, str], tmp_path: Path
) -> None:
    storage = FileSystemStorage(settings.storage_path)
    save(client, headers, "Alt", "alt")
    target = tmp_path / "export"
    export_bag(settings, storage, target)
    (target / "saved_searches.jsonl").unlink()
    assert import_bag(settings, storage, target)["saved_searches"] == 0
    # A broken saved search aborts the import before any row is written.
    broken = tmp_path / "broken"
    shutil.copytree(target, broken)
    row = {"id": "01900000-0000-7000-8000-000000000000", "name": "", "query": "x"}
    (broken / "saved_searches.jsonl").write_text(json.dumps(row) + "\n")
    with pytest.raises(ExportError, match="saved search"):
        import_bag(settings, storage, broken)


def test_migration_downgrades_and_upgrades(settings: Settings, client: TestClient) -> None:
    config = migration_config()
    command.downgrade(config, "0011_token_scopes")
    with connection(settings) as conn:
        assert conn.execute("SELECT to_regclass('saved_search') AS t").fetchone() == {"t": None}
    command.upgrade(config, "head")
    with connection(settings) as conn:
        found = conn.execute("SELECT to_regclass('saved_search')::text AS t").fetchone()
    assert found == {"t": "saved_search"}

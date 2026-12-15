"""Wiedervorlage: ADR-0045, migration 0013_reminders."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from bag.cli import migration_config
from bag.config import Settings
from bag.db import connection
from bag.export import export_bag
from bag.importer import import_bag
from bag.storage import FileSystemStorage
from bag.worker import Worker
from fastapi.testclient import TestClient
from helpers import drain, upgrade
from test_search_fields import add_user, found, text

pytestmark = pytest.mark.integration


def at(days: float) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def remind(client: TestClient, headers: dict[str, str], item: str, when: str) -> dict[str, object]:
    response = client.put(f"/api/v1/items/{item}/reminder", json={"at": when}, headers=headers)
    assert response.status_code == 200, response.text
    result: dict[str, object] = response.json()
    return result


def reminders(client: TestClient, headers: dict[str, str], **params: object) -> list[str]:
    response = client.get("/api/v1/reminders", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return [row["id"] for row in response.json()["items"]]


def test_reminders_are_listed_soonest_first_and_split_by_due(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    later, soon, overdue, none = (text(client, headers, f"Angebot {n}") for n in range(4))
    assert client.get(f"/api/v1/items/{later}", headers=headers).json()["remind_at"] is None
    remind(client, headers, later, at(30))
    remind(client, headers, soon, at(2))
    # A time in the past is allowed: the item is due at once.
    detail = remind(client, headers, overdue, at(-1))
    assert detail["remind_at"] is not None
    assert reminders(client, headers) == [overdue, soon, later]
    assert reminders(client, headers, due="true") == [overdue]
    assert reminders(client, headers, due="false") == [soon, later]
    feed = client.get("/api/v1/items", headers=headers).json()["items"]
    assert {row["id"] for row in feed if row["remind_at"]} == {later, soon, overdue}

    # Setting again replaces the time; "Erledigt" clears it, twice is fine.
    remind(client, headers, overdue, at(7))
    assert reminders(client, headers, due="true") == []
    for _ in range(2):
        cleared = client.delete(f"/api/v1/items/{later}/reminder", headers=headers)
        assert cleared.status_code == 200 and cleared.json()["remind_at"] is None
    assert reminders(client, headers) == [soon, overdue]
    # A reminder never changes the item itself or creates another one.
    assert client.get(f"/api/v1/items/{none}", headers=headers).json()["content"] == "Angebot 3"
    assert len(client.get("/api/v1/items", headers=headers).json()["items"]) == 4


def test_query_finds_items_with_reminders_and_due_ones(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    due = text(client, headers, "Kündigung Strom")
    upcoming = text(client, headers, "Kündigung Handy")
    text(client, headers, "Kündigung Zeitung")
    remind(client, headers, due, at(-0.01))
    remind(client, headers, upcoming, at(10))
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))
    assert found(client, headers, "kündigung ist:fällig") == [due]
    assert found(client, headers, "kündigung ist:due") == [due]
    assert set(found(client, headers, "kündigung ist:wiedervorlage")) == {due, upcoming}
    assert len(found(client, headers, "kündigung -ist:wiedervorlage")) == 1


def test_reminder_input_is_checked_and_owner_scoped(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    item = text(client, headers, "Vertrag")
    url = f"/api/v1/items/{item}/reminder"
    for body in (
        {"at": "2030-01-01T08:00:00"},  # no time zone
        {"at": "morgen"},
        {},
        {"at": at(1), "extra": 1},
        {"at": at(3700)},  # more than ten years ahead
    ):
        assert client.put(url, json=body, headers=headers).status_code == 422, body
    assert client.get("/api/v1/reminders", params={"limit": 0}, headers=headers).status_code == 422

    remind(client, headers, item, at(1))
    other = add_user(settings, "other")
    assert reminders(client, other) == []
    assert client.put(url, json={"at": at(2)}, headers=other).status_code == 404
    assert client.delete(url, headers=other).status_code == 404
    missing = "01a1fb3e-59c5-71f6-aa43-69157f98da25"
    response = client.put(f"/api/v1/items/{missing}/reminder", json={"at": at(1)}, headers=headers)
    assert response.status_code == 404
    assert reminders(client, headers) == [item]


def test_trash_hides_a_reminder_and_restore_brings_it_back(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    item = text(client, headers, "Reifenwechsel")
    remind(client, headers, item, at(-1))
    assert client.delete(f"/api/v1/items/{item}", headers=headers).status_code == 204
    assert reminders(client, headers, due="true") == []
    url = f"/api/v1/items/{item}/reminder"
    assert client.put(url, json={"at": at(1)}, headers=headers).status_code == 404
    restored = client.post(f"/api/v1/items/{item}/restore", headers=headers).json()
    assert restored["remind_at"] is not None
    assert reminders(client, headers, due="true") == [item]


def test_paging(settings: Settings, client: TestClient, headers: dict[str, str]) -> None:
    items = [text(client, headers, f"Termin {n}") for n in range(5)]
    for n, item in enumerate(items):
        remind(client, headers, item, at(n + 1))
    page = client.get("/api/v1/reminders", params={"limit": 2}, headers=headers).json()
    assert [row["id"] for row in page["items"]] == items[:2] and page["next_offset"] == 2
    last = client.get("/api/v1/reminders", params={"offset": 4}, headers=headers).json()
    assert [row["id"] for row in last["items"]] == items[4:] and last["next_offset"] is None


def test_export_and_import_keep_reminders(
    settings: Settings, client: TestClient, headers: dict[str, str], tmp_path: Path
) -> None:
    storage = FileSystemStorage(settings.storage_path)
    kept = text(client, headers, "Behalten")
    text(client, headers, "Ohne")
    remind_at = remind(client, headers, kept, at(5))["remind_at"]
    target = tmp_path / "export"
    export_bag(settings, storage, target)
    lines = [json.loads(line) for line in (target / "items.jsonl").read_text().splitlines()]
    assert sorted(row["remind_at"] is not None for row in lines) == [False, True]

    # An export from before 0013 has no remind_at: it imports without reminders.
    legacy = tmp_path / "legacy"
    export_bag(settings, storage, legacy)
    (legacy / "items.jsonl").write_text(
        "".join(
            json.dumps({k: v for k, v in row.items() if k != "remind_at"}) + "\n" for row in lines
        )
    )
    for source, expected in ((legacy, []), (target, [kept])):
        with connection(settings) as conn:
            for table in ("job", "processing_run", "relation", "blob", "item"):
                conn.execute(f"DELETE FROM {table}")
        import_bag(settings, storage, source)
        assert reminders(client, headers) == expected
    detail = client.get(f"/api/v1/items/{kept}", headers=headers).json()
    assert detail["remind_at"] == remind_at


def test_migration_0013_round_trip(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    config = migration_config()
    item = text(client, headers, "Vorher")
    remind(client, headers, item, at(1))
    # Without the test shim, which keeps remind_at for older migrations.
    command.downgrade(config, "0012_saved_searches")
    try:
        with connection(settings) as conn:
            column = conn.execute(
                "SELECT count(*) AS n FROM information_schema.columns "
                "WHERE table_name = 'item' AND column_name = 'remind_at'"
            ).fetchone()
        assert column == {"n": 0}
    finally:
        upgrade(settings, config)
    assert reminders(client, headers) == []
    remind(client, headers, item, at(1))
    assert reminders(client, headers) == [item]

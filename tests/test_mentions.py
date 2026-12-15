"""Mentions in notes: ADR-0046."""

import json
from pathlib import Path
from uuid import UUID

import pytest
from bag.config import Settings
from bag.db import connection
from bag.export import export_bag
from bag.importer import import_bag
from bag.maintenance import purge_items
from bag.mentions import MAX_MENTIONS, mentioned_ids
from bag.storage import FileSystemStorage
from fastapi.testclient import TestClient
from test_search_fields import add_user, text

pytestmark = pytest.mark.integration


def mentioned_in(client: TestClient, headers: dict[str, str], item: str) -> list[str]:
    response = client.get(f"/api/v1/items/{item}/mentioned-in", headers=headers)
    assert response.status_code == 200, response.text
    return [row["id"] for row in response.json()["items"]]


def note(client: TestClient, headers: dict[str, str], item: str, value: str | None) -> None:
    response = client.patch(f"/api/v1/items/{item}", json={"user_note": value}, headers=headers)
    assert response.status_code == 200, response.text


def links(client: TestClient, headers: dict[str, str], item: str) -> list[str]:
    response = client.get(f"/api/v1/items/{item}/links", headers=headers)
    return [row["id"] for row in response.json()["items"]]


def test_mention_syntax() -> None:
    a, b = "01a0de51-0fcc-7089-ae37-1a0e48153325", "01A0DE51-0FCC-7089-AE37-1A0E48153326"
    texts = [f"Siehe [[{a}|Angebot]] und [[{b}]], wieder [[{a}]].", None, f"[[{b}|x|y]]"]
    assert mentioned_ids(texts) == [UUID(a), UUID(b)]
    # Not mentions: no id, a broken bracket, a label over a line break.
    assert mentioned_ids(["[[Notiz]]", f"[{a}]", f"[[{a}|zwei\nZeilen]]", ""]) == []
    many = " ".join(f"[[{UUID(int=n)}]]" for n in range(1, MAX_MENTIONS + 20))
    assert len(mentioned_ids([many])) == MAX_MENTIONS


def test_text_and_note_mentions_show_on_the_mentioned_item(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    offer = text(client, headers, "Angebot Stadtwerke")
    contract = text(client, headers, "Vertrag Strom")
    idea = text(client, headers, f"Vergleichen: [[{offer}|Angebot]] gegen [[{contract}]]")
    assert mentioned_in(client, headers, offer) == [idea]
    assert mentioned_in(client, headers, contract) == [idea]
    assert mentioned_in(client, headers, idea) == []
    # Mentions are not the neutral links of ADR-0030 and change neither item.
    assert links(client, headers, offer) == []
    assert client.get(f"/api/v1/items/{offer}", headers=headers).json()["user_note"] is None

    # A note on another item mentions too, and follows every edit of the note.
    reminder = text(client, headers, "Kündigungsfrist")
    note(client, headers, reminder, f"bis Ende März, siehe [[{contract}|Vertrag]]")
    assert mentioned_in(client, headers, contract) == [reminder, idea]
    note(client, headers, reminder, f"jetzt [[{offer}]]")
    assert mentioned_in(client, headers, contract) == [idea]
    assert mentioned_in(client, headers, offer) == [reminder, idea]
    note(client, headers, reminder, None)
    assert mentioned_in(client, headers, offer) == [idea]
    # Editing the note of a text item keeps the mentions in its text.
    note(client, headers, idea, "ohne Verweis")
    assert mentioned_in(client, headers, offer) == [idea]


def test_unknown_foreign_and_self_mentions_are_ignored(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    other = add_user(settings, "other")
    theirs = text(client, other, "Fremd")
    mine = text(client, headers, "Eigenes")
    missing = "01a1fb3e-59c5-71f6-aa43-69157f98da25"
    item = text(client, headers, f"[[{theirs}]] [[{missing}]] [[{mine}]]")
    note(client, headers, item, f"[[{item}|ich selbst]]")
    with connection(settings) as conn:
        rows = conn.execute(
            "SELECT target_item_id FROM relation WHERE relation_type = 'mentions'"
        ).fetchall()
    assert [str(row["target_item_id"]) for row in rows] == [mine]
    assert client.get(f"/api/v1/items/{theirs}/mentioned-in", headers=headers).status_code == 404
    assert mentioned_in(client, other, theirs) == []


def test_trash_hides_and_purge_removes_mentions(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    target = text(client, headers, "Ziel")
    source = text(client, headers, f"Erwähnt [[{target}]]")
    assert client.delete(f"/api/v1/items/{source}", headers=headers).status_code == 204
    assert mentioned_in(client, headers, target) == []
    client.post(f"/api/v1/items/{source}/restore", headers=headers)
    assert mentioned_in(client, headers, target) == [source]
    # A trashed target answers 404, like its links.
    client.delete(f"/api/v1/items/{target}", headers=headers)
    assert client.get(f"/api/v1/items/{target}/mentioned-in", headers=headers).status_code == 404
    with connection(settings) as conn:
        conn.execute(
            "UPDATE item SET deleted_at = now() - interval '400 days' WHERE id = %s", (target,)
        )
    purge_items(settings)
    with connection(settings) as conn:
        left = conn.execute("SELECT count(*) AS n FROM relation WHERE relation_type = 'mentions'")
        assert left.fetchone() == {"n": 0}


def test_export_and_import_keep_mentions(
    settings: Settings, client: TestClient, headers: dict[str, str], tmp_path: Path
) -> None:
    storage = FileSystemStorage(settings.storage_path)
    target = text(client, headers, "Ziel")
    source = text(client, headers, f"Mit [[{target}|Ziel]]")
    export_bag(settings, storage, tmp_path / "export")
    lines = (tmp_path / "export" / "relations.jsonl").read_text().splitlines()
    assert [json.loads(line)["relation_type"] for line in lines] == ["mentions"]
    with connection(settings) as conn:
        for table in ("job", "processing_run", "relation", "blob", "item"):
            conn.execute(f"DELETE FROM {table}")
    import_bag(settings, storage, tmp_path / "export")
    assert mentioned_in(client, headers, target) == [source]

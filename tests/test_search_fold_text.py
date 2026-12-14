"""Accent folding of the extracted text: ADR-0029, migration 0009_fold_text."""

import pytest
from alembic import command
from bag.cli import migration_config
from bag.config import Settings
from bag.db import connection
from bag.storage import FileSystemStorage
from bag.worker import Worker
from fastapi.testclient import TestClient
from helpers import drain
from test_search_fields import fields, found, patch, text
from test_search_followups import index_is_current

pytestmark = pytest.mark.integration


def test_extracted_text_is_found_without_accents(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    cafe = text(client, headers, "Café am Wochenmarkt")
    creme = text(client, headers, "Ein Rezept für Crème brûlée und Gnocchi")
    plain = text(client, headers, "Cafe ohne Akzent")
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))

    # The device test of 2026-11-21: 'cafe' did not find a saved text that says 'Café'.
    assert set(found(client, headers, "cafe")) == {cafe, plain}
    assert set(found(client, headers, "café")) == {cafe, plain}
    assert found(client, headers, "creme brulee") == [creme]
    assert fields(client, headers, "brulee") == {creme: ["content"]}
    # The written words are unchanged: stemmed and exact matches as before.
    assert found(client, headers, "wochenmarkt") == [cafe]
    assert found(client, headers, "rezept") == [creme]
    assert index_is_current(settings)


def test_a_tag_change_keeps_the_folded_text_words(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    item = text(client, headers, "Notizen aus dem Café")
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))
    patch(client, headers, item, tags=["Ausflug"])
    assert found(client, headers, "cafe") == [item]
    response = client.patch(
        "/api/v1/tags/" + client.get("/api/v1/tags", headers=headers).json()[0]["id"],
        json={"name": "Reise"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert found(client, headers, "cafe") == [item]
    assert found(client, headers, "reise") == [item]
    assert index_is_current(settings)


def test_migration_0009_round_trip(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    config = migration_config()
    item = text(client, headers, "Treffen im Café")
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))
    command.downgrade(config, "0008_pinned")
    try:
        with connection(settings) as conn:
            functions = conn.execute(
                "SELECT count(*) AS n FROM pg_proc WHERE proname = 'bag_body_vector'"
            ).fetchone()
        assert functions == {"n": 0}
        # Version 0008 indexes the text as written again, and its vectors are exact.
        assert found(client, headers, "cafe") == []
        assert found(client, headers, "café") == [item]
        assert index_is_current(settings)
    finally:
        command.upgrade(config, "head")
    assert found(client, headers, "cafe") == [item]
    assert index_is_current(settings)

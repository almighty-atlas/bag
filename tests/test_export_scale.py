"""Export → empty bag → import, compared row by row and object by object (vision Q-01).

The data is generated directly with SQL and `FileSystemStorage.put`, covering every kind,
blob role, tag provenance, collections, both relation shapes (ADR-0030), the Merkliste
(ADR-0028), trash, field provenance (ADR-0031) and awkward Unicode. The default size keeps
CI fast; `BAG_ROUNDTRIP_ITEMS=10000 uv run pytest tests/test_export_scale.py` runs the
large variant.
"""

import hashlib
import io
import json
import os
import random
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from bag.api import create_app
from bag.cli import initialize
from bag.config import Settings
from bag.db import connection
from bag.export import export_bag
from bag.ids import uuid7
from bag.importer import import_bag
from bag.storage import FileSystemStorage
from fastapi.testclient import TestClient
from helpers import PDF, encode_image, photo
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.integration

ITEMS = int(os.getenv("BAG_ROUNDTRIP_ITEMS", "500"))

# Columns that the export does not carry, per table; everything else must match exactly.
# owner_id differs by design (the import adopts the target owner). Membership rows of tags
# and collections are exported as (item, provenance) pairs without their own ID or
# timestamp (ADR-0014); the import gives them new ones.
IGNORED: dict[str, set[str]] = {
    "item": {"owner_id"},
    "blob": {"owner_id"},
    "tag": {"owner_id"},
    "item_tag": {"owner_id", "id", "created_at"},
    "collection": {"owner_id"},
    "item_collection": {"owner_id", "id", "created_at"},
    "relation": {"owner_id"},
    "processing_run": {"owner_id"},
}

TRICKY_TEXT = [
    "Grüße aus Köln 💼 — „Zitat“ ‹ok›",
    "tab\there\r\nwindows line line separator paragraph",
    "zero​width and combining é and ﬁ ligature",
    "<script>alert(1)</script> & \"quotes\" 'single'",
    "日本語のテキスト・中文文本・한국어",
    "RTL: مرحبا بالعالم שלום",
    "\\backslash\\ and \\u0000 literal and % _ like wildcards",
    "a" * 5000,
]
NAMES = ["lesen", "Rechnung", "Urlaub 2025", "ß-straße", "Ünïcödé", "日本", "a/b", "x" * 120]
PROCESSORS = ("text", "language", "url_fetch", "pdf_text", "thumbnail")


def _now(rng: random.Random, days: int = 2000) -> datetime:
    base = datetime(2024, 1, 1, tzinfo=UTC)
    return base + timedelta(seconds=rng.randrange(days * 86_400), microseconds=rng.randrange(10**6))


def seed(settings: Settings, storage: FileSystemStorage, owner: UUID, count: int) -> None:
    """Insert `count` items of every shape for one owner, deterministically."""
    rng = random.Random(20261215)
    thumbnails = [
        encode_image(photo((64 + i, 48)), "WEBP") for i in range(3)
    ]  # real, decodable thumbnails: the import screens them (ADR-0023)
    originals = [PDF, b"%PDF-1.4\nnot really\n%%EOF\n", *(os.urandom(300) for _ in range(20))]
    stored_originals = [storage.put(io.BytesIO(data), len(data) + 1) for data in originals]
    stored_thumbnails = [storage.put(io.BytesIO(data), len(data) + 1) for data in thumbnails]
    items: list[dict[str, Any]] = []
    blobs: list[tuple[Any, ...]] = []
    runs: list[tuple[Any, ...]] = []
    for index in range(count):
        item_id = uuid7()
        kind = ("text", "url", "file", "document", "image")[index % 5]
        created = _now(rng)
        captured = created - timedelta(days=rng.randrange(0, 400))
        updated = created + timedelta(minutes=rng.randrange(0, 10_000))
        text = rng.choice(TRICKY_TEXT) + f" #{index}"
        metadata: dict[str, Any] = {}
        row: dict[str, Any] = {
            "id": item_id,
            "client_capture_id": uuid7() if index % 3 else None,
            "kind": kind,
            "source": rng.choice(["web", "api", "cli", "share", "import"]),
            "source_application": rng.choice([None, "Safari", "Firefox 🦊"]),
            "source_url": None,
            "mime_type": None,
            "language": rng.choice([None, "de", "en"]),
            "original_filename": None,
            "title": rng.choice([None, text[:80], ""]),
            "user_note": rng.choice([None, "Notiz: " + text[:200]]),
            "content": None,
            "extracted_text": None,
            "content_hash": hashlib.sha256(f"{index}".encode()).hexdigest(),
            "processing_status": rng.choice(["ready", "ready", "partial", "failed", "queued"]),
            "pinned_at": updated if index % 7 == 0 else None,
            "created_at": created,
            "captured_at": captured,
            "updated_at": updated,
            "deleted_at": updated + timedelta(days=1) if index % 11 == 0 else None,
        }
        if kind == "text":
            row.update(content=text, mime_type="text/plain", extracted_text=text)
        elif kind == "url":
            url = f"https://example.org/pfad/{index}?q=ä&x=%20#frag"
            row.update(source_url=url, content=url, extracted_text="Seitentext " + text)
            metadata = {
                "page": {"description": text[:300], "site_name": "Beispiel"},
                "fields": {
                    "title": {"source": rng.choice(["user", "url_fetch"]), "hint": "og:title"}
                },
            }
            snapshot = f"<html><body>{index}</body></html>".encode()
            stored = storage.put(io.BytesIO(snapshot), len(snapshot) + 1)
            blobs.append((uuid7(), item_id, "snapshot", stored, "text/html", created))
        else:
            choice = rng.randrange(len(stored_originals))  # shared objects across items
            stored = stored_originals[choice]
            mime = {"document": "application/pdf", "image": "image/png"}.get(
                kind, "application/octet-stream"
            )
            row.update(
                mime_type=mime,
                original_filename=f"Datei {index} – {rng.choice(NAMES)}.bin",
                content_hash=stored.sha256,
                extracted_text=text if kind == "document" else None,
            )
            blobs.append((uuid7(), item_id, "original", stored, mime, created))
            if kind == "image" and index % 2 == 0:
                thumb = stored_thumbnails[index % len(stored_thumbnails)]
                blobs.append((uuid7(), item_id, "thumbnail", thumb, "image/webp", updated))
        row["metadata"] = Jsonb(metadata)
        items.append(row)
        for processor in rng.sample(PROCESSORS, rng.randrange(1, 4)):
            status = rng.choice(["succeeded", "failed", "skipped", "pending"])
            runs.append(
                (
                    uuid7(),
                    item_id,
                    processor,
                    status,
                    rng.randrange(0, 4),
                    "Fehler: ünexpected" if status == "failed" else None,
                    created if status != "pending" else None,
                    updated if status in ("succeeded", "failed", "skipped") else None,
                )
            )
    columns = list(items[0])
    with connection(settings) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                f"INSERT INTO item (owner_id, {', '.join(columns)}) "
                f"VALUES (%(owner)s, {', '.join(f'%({c})s' for c in columns)})",
                [{**row, "owner": owner} for row in items],
            )
            cur.executemany(
                "INSERT INTO blob (id, owner_id, item_id, role, storage_key, sha256, size_bytes, "
                "mime_type, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    (bid, owner, iid, role, s.storage_key, s.sha256, s.size_bytes, mime, at)
                    for bid, iid, role, s, mime, at in blobs
                ],
            )
            cur.executemany(
                "INSERT INTO processing_run (id, owner_id, item_id, processor, status, attempts, "
                "last_error, started_at, finished_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [(run[0], owner, *run[1:]) for run in runs],
            )
            ids = [row["id"] for row in items]
            tag_ids = [uuid7() for _ in NAMES]
            collection_ids = [uuid7() for _ in NAMES[:4]]
            cur.executemany(
                "INSERT INTO tag (id, owner_id, name, created_at) VALUES (%s, %s, %s, %s)",
                [(tid, owner, name, _now(rng)) for tid, name in zip(tag_ids, NAMES, strict=True)],
            )
            cur.executemany(
                "INSERT INTO collection (id, owner_id, name, created_at) VALUES (%s, %s, %s, %s)",
                [
                    (cid, owner, f"Sammlung {name}", _now(rng))
                    for cid, name in zip(collection_ids, NAMES, strict=False)
                ],
            )
            cur.executemany(
                "INSERT INTO item_tag (id, owner_id, item_id, tag_id, created_by, confidence) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                [
                    (uuid7(), owner, iid, tid, by, conf)
                    for iid in ids[::2]
                    for tid in rng.sample(tag_ids, rng.randrange(1, 3))
                    for by, conf in [rng.choice([("user", None), ("system", 1.0), ("ai", 0.42)])]
                ],
            )
            cur.executemany(
                "INSERT INTO item_collection (id, owner_id, item_id, collection_id) "
                "VALUES (%s, %s, %s, %s)",
                [(uuid7(), owner, iid, rng.choice(collection_ids)) for iid in ids[::3]],
            )
            pairs = {tuple(sorted(rng.sample(ids, 2))) for _ in range(count // 2)}
            relations: list[tuple[Any, ...]] = [
                (uuid7(), owner, a, b, "related_to", "user", None, Jsonb({}), _now(rng))
                for a, b in pairs
            ]
            relations += [
                (
                    uuid7(),
                    owner,
                    ids[i],
                    ids[i - 1],
                    "duplicate_of",
                    "system",
                    1.0,
                    Jsonb({"reason": "same content_hash"}),
                    _now(rng),
                )
                for i in range(5, count, 13)
            ]
            cur.executemany(
                "INSERT INTO relation (id, owner_id, source_item_id, target_item_id, "
                "relation_type, created_by, confidence, metadata, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                relations,
            )


def _canonical(value: Any) -> Any:
    if isinstance(value, datetime | UUID):
        return str(value)
    return value


def snapshot(settings: Settings) -> dict[str, list[str]]:
    """Every exported table as a sorted list of canonical JSON rows."""
    tables: dict[str, list[str]] = {}
    with connection(settings) as conn:
        for table, ignored in IGNORED.items():
            rows = conn.execute(
                # Search columns are trigger-maintained; casting keeps them comparable.
                f"SELECT *, search_vector::text AS search_vector, "
                f"search_head::text AS search_head FROM {table}"
                if table == "item"
                else f"SELECT * FROM {table}"
            ).fetchall()
            tables[table] = sorted(
                json.dumps(
                    {k: _canonical(v) for k, v in row.items() if k not in ignored},
                    sort_keys=True,
                    ensure_ascii=False,
                )
                for row in rows
            )
    return tables


def objects(settings: Settings, storage: FileSystemStorage) -> dict[str, str]:
    """storage_key → SHA-256 of the bytes on disk, for every referenced object."""
    with connection(settings) as conn:
        keys = [r["storage_key"] for r in conn.execute("SELECT DISTINCT storage_key FROM blob")]
    result = {}
    for key in keys:
        result[key] = hashlib.sha256((storage.root / key).read_bytes()).hexdigest()
    return result


def searches(client: TestClient, headers: dict[str, str]) -> dict[str, list[str]]:
    found = {}
    for query in ("Köln", "Rechnung", "Seitentext", "日本語", "line", "pfad", "Datei", "lesen"):
        response = client.get("/api/v1/search", params={"q": query}, headers=headers)
        assert response.status_code == 200, response.text
        found[query] = [row["id"] for row in response.json()["results"]]
    return found


def _difference(missing: list[str], extra: list[str]) -> str:
    """The columns that differ between the first missing row and its counterpart."""
    if not missing:
        return f"unexpected row {extra[0][:300]}"
    old = json.loads(missing[0])
    match: dict[str, object] = next(
        (json.loads(row) for row in extra if json.loads(row).get("id") == old.get("id")),
        json.loads(extra[0]) if extra else {},
    )
    columns = sorted(k for k in old.keys() | match.keys() if old.get(k) != match.get(k))
    shown = {k: (str(old.get(k))[:80], str(match.get(k))[:80]) for k in columns}
    return f"{len(missing)} rows differ, e.g. id {old.get('id')}: {shown}"


def assert_same(before: dict[str, list[str]], after: dict[str, list[str]]) -> None:
    for table in before:
        if before[table] == after[table]:
            continue
        missing = sorted(set(before[table]) - set(after[table]))
        extra = sorted(set(after[table]) - set(before[table]))
        pytest.fail(
            f"{table}: {len(before[table])} rows before, {len(after[table])} after; "
            + _difference(missing, extra)
        )


@pytest.fixture
def restored(settings: Settings, tmp_path: Path) -> Iterator[Settings]:
    yield settings.model_copy(update={"storage_path": tmp_path / "restored"})


def test_round_trip_at_scale_is_lossless_and_idempotent(
    settings: Settings, restored: Settings, token: str, tmp_path: Path
) -> None:
    storage = FileSystemStorage(settings.storage_path)
    with connection(settings) as conn:
        owner = conn.execute('SELECT id FROM "user"').fetchone()
    assert owner is not None
    seed(settings, storage, owner["id"], ITEMS)
    before = snapshot(settings)
    before_objects = objects(settings, storage)
    with TestClient(create_app(settings)) as client:
        before_search = searches(client, {"Authorization": f"Bearer {token}"})
    assert len(before["item"]) == ITEMS
    assert any(before_search.values()), "the sample queries must find something"

    target = tmp_path / "export"
    exported = export_bag(settings, storage, target)
    assert exported["items"] == ITEMS

    # An empty bag: no rows, a fresh owner and an empty storage directory.
    with connection(settings) as conn:
        conn.execute('TRUNCATE TABLE "user" CASCADE')
    new_token = initialize(restored)
    assert new_token is not None
    restored_storage = FileSystemStorage(restored.storage_path)
    counts = import_bag(restored, restored_storage, target)
    assert counts["items"] == ITEMS and counts["invalid_thumbnails"] == 0

    assert_same(before, snapshot(restored))
    assert objects(restored, restored_storage) == before_objects
    assert all(key.endswith(digest) for key, digest in before_objects.items())
    with TestClient(create_app(restored)) as client:
        assert searches(client, {"Authorization": f"Bearer {new_token}"}) == before_search

    # A second import of the same export changes nothing.
    again = import_bag(restored, restored_storage, target)
    assert {k: v for k, v in again.items() if k != "objects"} == dict.fromkeys(
        (
            "items",
            "blobs",
            "tags",
            "collections",
            "relations",
            "processing_runs",
            "saved_searches",
            "invalid_thumbnails",
        ),
        0,
    )
    assert_same(before, snapshot(restored))

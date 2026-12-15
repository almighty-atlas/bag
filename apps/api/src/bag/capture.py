import hashlib
import logging
import re
from typing import Any, BinaryIO
from uuid import UUID

import filetype
import psycopg
from fastapi import HTTPException
from pydantic import ValidationError

from bag.config import Settings
from bag.db import Row, connection
from bag.ids import uuid7
from bag.jobs import reprocess, schedule
from bag.mentions import sync_mentions
from bag.organize import COLLECTIONS_SQL, TAGS_SQL, set_item_named
from bag.preview import THUMBNAIL_AVAILABLE_SQL
from bag.schemas import (
    CaptureResponse,
    FieldSource,
    FileCapture,
    ItemResponse,
    ItemUpdate,
    LinkCheck,
    LinkPreview,
    MailInfo,
    PageArchive,
    ProcessingRunResponse,
    RecognisedText,
    TextCapture,
    UrlCapture,
)
from bag.storage import BlobStorage, StoredBlob

logger = logging.getLogger("bag.capture")


def capture_text(settings: Settings, owner_id: UUID, payload: TextCapture) -> CaptureResponse:
    return _capture(settings, owner_id, payload)


def capture_url(settings: Settings, owner_id: UUID, payload: UrlCapture) -> CaptureResponse:
    return _capture(settings, owner_id, payload)


def capture_file(
    settings: Settings,
    owner_id: UUID,
    payload: FileCapture,
    source: BinaryIO,
    filename: str,
    storage: BlobStorage,
) -> CaptureResponse:
    if len(filename) > 1024:
        raise HTTPException(422, "Filename too long")
    try:
        FileCapture.postgres_text(filename)
    except ValueError as exc:
        raise HTTPException(422, "Invalid filename") from exc
    return _capture(settings, owner_id, payload, source, filename, storage)


def _capture(
    settings: Settings,
    owner_id: UUID,
    payload: TextCapture | FileCapture | UrlCapture,
    source: BinaryIO | None = None,
    filename: str | None = None,
    storage: BlobStorage | None = None,
) -> CaptureResponse:
    with connection(settings) as conn:
        # Serializing captures per owner makes both replay and duplicate detection atomic.
        conn.execute('SELECT id FROM "user" WHERE id = %s FOR UPDATE', (owner_id,))
        existing: Row | None = None
        if payload.client_capture_id is not None:
            existing = conn.execute(
                "SELECT id, processing_status FROM item "
                "WHERE owner_id = %s AND client_capture_id = %s",
                (owner_id, payload.client_capture_id),
            ).fetchone()
        if existing is not None:
            relation = conn.execute(
                "SELECT target_item_id FROM relation WHERE owner_id = %s "
                "AND source_item_id = %s AND relation_type = 'duplicate_of' "
                "ORDER BY created_at, id LIMIT 1",
                (owner_id, existing["id"]),
            ).fetchone()
            result = CaptureResponse(
                id=existing["id"],
                processing_status=existing["processing_status"],
                duplicate_of=relation["target_item_id"] if relation else None,
            )
        else:
            blob: StoredBlob | None = None
            source_url: str | None = None
            mime_type: str | None
            if isinstance(payload, TextCapture):
                content: str | None = payload.content
                digest = hashlib.sha256(payload.content.encode("utf-8")).hexdigest()
                mime_type = "text/plain"
                kind = "text"
            elif isinstance(payload, UrlCapture):
                source_url = payload.url
                content = payload.url
                digest = hashlib.sha256(payload.url.encode("utf-8")).hexdigest()
                mime_type = None
                kind = "url"
            else:
                assert source is not None and storage is not None
                sample = source.read(8192)
                source.seek(0)
                mime_type = filetype.guess_mime(sample) or "application/octet-stream"
                kind = "image" if mime_type.startswith("image/") else "file"
                if mime_type == "application/pdf":
                    kind = "document"
                blob = storage.put(source, settings.max_upload_bytes)
                digest = blob.sha256
                content = None
            # Link to a root that is not itself a duplicate: created_at is the transaction
            # start, so under concurrency a duplicate may carry an earlier timestamp.
            duplicate = conn.execute(
                "SELECT i.id FROM item i WHERE i.owner_id = %s AND i.content_hash = %s "
                "AND i.deleted_at IS NULL AND NOT EXISTS (SELECT 1 FROM relation r "
                "WHERE r.owner_id = i.owner_id AND r.source_item_id = i.id "
                "AND r.relation_type = 'duplicate_of') ORDER BY i.created_at, i.id LIMIT 1",
                (owner_id, digest),
            ).fetchone()
            item_id = uuid7()
            conn.execute(
                "INSERT INTO item (id, owner_id, client_capture_id, kind, source, "
                "content, user_note, content_hash, mime_type, original_filename, source_url, "
                "processing_status, captured_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'queued', "
                "coalesce(%s, now()))",
                (
                    item_id,
                    owner_id,
                    payload.client_capture_id,
                    kind,
                    payload.source,
                    content,
                    payload.user_note,
                    digest,
                    mime_type,
                    filename,
                    source_url,
                    payload.captured_at,
                ),
            )
            # Mentions in a new text or its note become links right away (ADR-0046).
            sync_mentions(
                conn, owner_id, item_id, [content if kind == "text" else None, payload.user_note]
            )
            if blob is not None:
                conn.execute(
                    "INSERT INTO blob (id, owner_id, item_id, role, storage_key, sha256, "
                    "size_bytes, mime_type) VALUES (%s, %s, %s, 'original', %s, %s, %s, %s)",
                    (
                        uuid7(),
                        owner_id,
                        item_id,
                        blob.storage_key,
                        blob.sha256,
                        blob.size_bytes,
                        mime_type,
                    ),
                )
            duplicate_id = duplicate["id"] if duplicate else None
            if duplicate_id is not None:
                conn.execute(
                    "INSERT INTO relation (id, owner_id, source_item_id, target_item_id, "
                    "relation_type, created_by) VALUES (%s, %s, %s, %s, 'duplicate_of', 'system')",
                    (uuid7(), owner_id, item_id, duplicate_id),
                )
            # Jobs commit with the item: a stored capture is always scheduled, never orphaned.
            schedule(conn, settings, owner_id, item_id)
            result = CaptureResponse(
                id=item_id,
                processing_status="queued",
                duplicate_of=duplicate_id,
            )
    # The connection context commits before success is returned or logged.
    logger.info(
        "capture_stored",
        extra={
            "item_id": result.id,
            "owner_id": owner_id,
            "client_capture_id": payload.client_capture_id,
        },
    )
    return result


def get_item(settings: Settings, owner_id: UUID, item_id: UUID) -> ItemResponse:
    with connection(settings) as conn:
        row = conn.execute(
            "SELECT id, kind, source, title, content, user_note, mime_type, original_filename, "
            "content_hash, source_url, extracted_text, language, processing_status, pinned_at, "
            f"remind_at, created_at, captured_at, updated_at, {TAGS_SQL}, "
            f"{COLLECTIONS_SQL}, {THUMBNAIL_AVAILABLE_SQL}, metadata FROM item "
            "WHERE owner_id = %s AND id = %s AND deleted_at IS NULL",
            (owner_id, item_id),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Item not found")
    metadata = row.pop("metadata")
    return ItemResponse.model_validate({**row, **provenance(row["kind"], metadata)})


def provenance(kind: str, metadata: dict[str, Any]) -> dict[str, Any]:
    """Link hints and field sources from item metadata (ADR-0031); unreadable parts are left out."""
    fields: dict[str, Any] = {}
    for name, source in (metadata.get("fields") or {}).items():
        try:
            fields[name] = FieldSource.model_validate(source)
        except ValidationError:
            continue
    link = None
    fetch = metadata.get("url_fetch") or {}
    page = fetch.get("page") if isinstance(fetch, dict) else None
    if kind == "url" and isinstance(page, dict):
        try:
            link = LinkPreview.model_validate({**page, "fetched_at": fetch.get("fetched_at")})
        except ValidationError:
            link = None
    check = None
    raw = metadata.get("link_check")
    if kind == "url" and isinstance(raw, dict):
        try:
            check = LinkCheck.model_validate(
                {**raw, "since": raw.get("since") or raw.get("failing_since")}
            )
        except ValidationError:
            check = None
    archive = None
    stored = fetch.get("archive") if isinstance(fetch, dict) else None
    if kind == "url" and isinstance(stored, dict) and "size_bytes" in stored:
        try:
            archive = PageArchive.model_validate(stored)
        except ValidationError:
            archive = None
    mail = None
    envelope = metadata.get("mail_text")
    if isinstance(envelope, dict) and "html" in envelope:
        try:
            mail = MailInfo.model_validate(envelope)
        except ValidationError:
            mail = None
    return {
        "link": link,
        "field_sources": fields,
        "recognised": recognised_text(metadata),
        "link_check": check,
        "archive": archive,
        "mail": mail,
    }


def recognised_text(metadata: dict[str, Any]) -> RecognisedText | None:
    """Whether the extracted text came from OCR (ADR-0040): whole image or some PDF pages."""
    image = metadata.get("ocr")
    if isinstance(image, dict) and isinstance(image.get("words"), int):
        confidence = image.get("confidence")
        return RecognisedText(
            pages=None,
            confidence=float(confidence) if isinstance(confidence, int | float) else None,
        )
    pdf = metadata.get("pdf_text")
    pages = pdf.get("ocr_pages") if isinstance(pdf, dict) else None
    if isinstance(pages, list) and pages and all(isinstance(page, int) for page in pages):
        return RecognisedText(pages=pages[:100], confidence=None)
    return None


def update_item(
    settings: Settings, owner_id: UUID, item_id: UUID, payload: ItemUpdate
) -> ItemResponse:
    """Apply user edits; a chosen language is marked so detection never overrides it."""
    changes = payload.model_dump(exclude_unset=True)
    with connection(settings) as conn:
        row = conn.execute(
            "SELECT id, kind, content FROM item WHERE owner_id = %s AND id = %s "
            "AND deleted_at IS NULL FOR UPDATE",
            (owner_id, item_id),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Item not found")
        if "user_note" in changes:
            # The note's mentions follow its text; a text item's own mentions stay (ADR-0046).
            text = row["content"] if row["kind"] == "text" else None
            sync_mentions(conn, owner_id, item_id, [text, changes["user_note"]])
        for kind in ("tag", "collection"):
            names = changes.pop(f"{kind}s", None)
            if names is not None:
                set_item_named(conn, kind, owner_id, item_id, names)
                changes.setdefault("_touched", True)
        touched = changes.pop("_touched", False)
        assignments = [f"{column} = %({column})s" for column in changes]
        if "language" in changes:
            assignments.append(
                # Creates metadata.language when detection has not written it yet, so the
                # marker also holds for links and items not processed so far.
                "metadata = jsonb_set(metadata, '{language}', "
                "coalesce(metadata->'language', '{}'::jsonb) || '{\"user\": true}'::jsonb)"
                if changes["language"] is not None
                else "metadata = metadata #- '{language,user}'"
            )
        if assignments or touched:
            conn.execute(
                f"UPDATE item SET {', '.join([*assignments, 'updated_at = now()'])} "
                "WHERE owner_id = %(owner_id)s AND id = %(item_id)s",
                {**changes, "owner_id": owner_id, "item_id": item_id},
            )
        if "title" in changes:
            # A title the user set or cleared is theirs: enrichment never fills it again
            # (ADR-0031). Same transaction, own statement: language may also touch metadata.
            conn.execute(
                "UPDATE item SET metadata = metadata || jsonb_build_object('fields', "
                "coalesce(metadata->'fields', '{}'::jsonb) || jsonb_build_object('title', "
                "jsonb_build_object('source', 'user', 'at', now(), 'cleared', %s::text IS NULL))) "
                "WHERE owner_id = %s AND id = %s",
                (changes["title"], owner_id, item_id),
            )
    logger.info("item_updated", extra={"item_id": item_id, "owner_id": owner_id})
    return get_item(settings, owner_id, item_id)


def trash_item(settings: Settings, owner_id: UUID, item_id: UUID) -> None:
    """Soft-delete; repeating it on a trashed item is a no-op, unknown items are 404."""
    with connection(settings) as conn:
        row = conn.execute(
            "UPDATE item SET deleted_at = coalesce(deleted_at, now()), "
            "updated_at = CASE WHEN deleted_at IS NULL THEN now() ELSE updated_at END "
            "WHERE owner_id = %s AND id = %s RETURNING id",
            (owner_id, item_id),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Item not found")
    logger.info("item_trashed", extra={"item_id": item_id, "owner_id": owner_id})


def restore_item(settings: Settings, owner_id: UUID, item_id: UUID) -> ItemResponse:
    with connection(settings) as conn:
        row = conn.execute(
            "UPDATE item SET deleted_at = NULL, "
            "updated_at = CASE WHEN deleted_at IS NULL THEN updated_at ELSE now() END "
            "WHERE owner_id = %s AND id = %s RETURNING id",
            (owner_id, item_id),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Item not found")
    logger.info("item_restored", extra={"item_id": item_id, "owner_id": owner_id})
    return get_item(settings, owner_id, item_id)


def _runs(
    conn: psycopg.Connection[Row], owner_id: UUID, item_id: UUID
) -> list[ProcessingRunResponse]:
    # A skipped run's stable reason token (e.g. the thumbnail's "too_large") comes from the
    # processor's own metadata; free-form text there is never passed on.
    rows = conn.execute(
        "SELECT r.processor, r.status, r.attempts, r.last_error, r.started_at, r.finished_at, "
        "CASE WHEN r.status = 'skipped' THEN i.metadata #>> ARRAY[r.processor, 'reason'] END "
        "AS skip_reason FROM processing_run r JOIN item i ON (i.owner_id = r.owner_id "
        "AND i.id = r.item_id) WHERE r.owner_id = %s AND r.item_id = %s ORDER BY r.processor",
        (owner_id, item_id),
    ).fetchall()
    return [
        ProcessingRunResponse.model_validate(
            {**row, "skip_reason": row["skip_reason"] if _token(row["skip_reason"]) else None}
        )
        for row in rows
    ]


def _token(value: str | None) -> bool:
    return value is not None and re.fullmatch(r"[a-z_]{1,40}", value) is not None


def get_processing(
    settings: Settings, owner_id: UUID, item_id: UUID
) -> list[ProcessingRunResponse]:
    with connection(settings) as conn:
        item = conn.execute(
            "SELECT id FROM item WHERE owner_id = %s AND id = %s AND deleted_at IS NULL",
            (owner_id, item_id),
        ).fetchone()
        if item is None:
            raise HTTPException(404, "Item not found")
        return _runs(conn, owner_id, item_id)


def reprocess_item(
    settings: Settings, owner_id: UUID, item_id: UUID
) -> list[ProcessingRunResponse]:
    with connection(settings) as conn:
        scheduled = reprocess(conn, settings, owner_id, item_id)
        if scheduled is None:
            raise HTTPException(404, "Item not found")
        result = _runs(conn, owner_id, item_id)
    logger.info("reprocess_scheduled", extra={"item_id": item_id, "owner_id": owner_id})
    return result

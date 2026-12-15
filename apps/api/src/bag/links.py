"""Neutral item links (ADR-0030): symmetric related_to relations made by the user.

A link is stored once per unordered pair, the smaller item id as source (migration
0010_neutral_links), so either direction finds, creates or removes the same row. Links
never change either item. A trashed item keeps its links hidden until it is restored.
"""

import logging
from datetime import datetime
from uuid import UUID

import psycopg
from fastapi import HTTPException

from bag.config import Settings
from bag.db import Row, connection
from bag.ids import uuid7
from bag.schemas import LinkedItem, LinkPage
from bag.search import SUMMARY_COLUMNS, summary_row

logger = logging.getLogger(__name__)


def _pair(item_id: UUID, other_id: UUID) -> tuple[UUID, UUID]:
    if item_id == other_id:
        raise HTTPException(422, "An item cannot be linked to itself")
    return (item_id, other_id) if item_id < other_id else (other_id, item_id)


def _require_live(conn: psycopg.Connection[Row], owner_id: UUID, *ids: UUID) -> None:
    """Both items exist for this owner and are not in the trash, else 404 (as for edits)."""
    rows = conn.execute(
        "SELECT id FROM item WHERE owner_id = %s AND id = ANY(%s) AND deleted_at IS NULL FOR SHARE",
        (owner_id, list(ids)),
    ).fetchall()
    if len(rows) != len(set(ids)):
        raise HTTPException(404, "Item not found")


def _linked(
    conn: psycopg.Connection[Row], owner_id: UUID, other_id: UUID, linked_at: datetime
) -> LinkedItem:
    row = conn.execute(
        f"SELECT {SUMMARY_COLUMNS} FROM item WHERE owner_id = %s AND id = %s",
        (owner_id, other_id),
    ).fetchone()
    assert row is not None
    return LinkedItem.model_validate({**summary_row(row), "linked_at": linked_at})


def link(
    settings: Settings, owner_id: UUID, item_id: UUID, other_id: UUID
) -> tuple[LinkedItem, bool]:
    """Link two live items; repeating it, in either direction, keeps the first link.

    Returns the other item with the link time, and whether the link is new.
    """
    source, target = _pair(item_id, other_id)
    with connection(settings) as conn:
        _require_live(conn, owner_id, source, target)
        created = conn.execute(
            "INSERT INTO relation (id, owner_id, source_item_id, target_item_id, relation_type, "
            "created_by) VALUES (%s, %s, %s, %s, 'related_to', 'user') "
            "ON CONFLICT (owner_id, source_item_id, target_item_id, relation_type) DO NOTHING "
            "RETURNING created_at",
            (uuid7(), owner_id, source, target),
        ).fetchone()
        if created is None:
            existing = conn.execute(
                "SELECT created_at FROM relation WHERE owner_id = %s AND source_item_id = %s "
                "AND target_item_id = %s AND relation_type = 'related_to'",
                (owner_id, source, target),
            ).fetchone()
            assert existing is not None
            linked_at = existing["created_at"]
        else:
            linked_at = created["created_at"]
        result = _linked(conn, owner_id, other_id, linked_at)
    if created is not None:
        logger.info(
            "item_linked", extra={"item_id": item_id, "other_id": other_id, "owner_id": owner_id}
        )
    return result, created is not None


def unlink(settings: Settings, owner_id: UUID, item_id: UUID, other_id: UUID) -> bool:
    """Remove the link between two live items; neither item changes. Idempotent.

    Returns whether a link was removed.
    """
    source, target = _pair(item_id, other_id)
    with connection(settings) as conn:
        _require_live(conn, owner_id, source, target)
        removed = conn.execute(
            "DELETE FROM relation WHERE owner_id = %s AND source_item_id = %s "
            "AND target_item_id = %s AND relation_type = 'related_to' RETURNING id",
            (owner_id, source, target),
        ).fetchone()
    if removed is not None:
        logger.info(
            "item_unlinked", extra={"item_id": item_id, "other_id": other_id, "owner_id": owner_id}
        )
    return removed is not None


def list_links(
    settings: Settings, owner_id: UUID, item_id: UUID, *, limit: int, offset: int
) -> LinkPage:
    """Live items linked to a live item, newest link first. Trashed partners stay hidden."""
    with connection(settings) as conn:
        _require_live(conn, owner_id, item_id)
        rows = conn.execute(
            f"SELECT {SUMMARY_COLUMNS}, l.linked_at FROM item JOIN ("
            "SELECT CASE WHEN source_item_id = %(item)s THEN target_item_id "
            "ELSE source_item_id END AS other, created_at AS linked_at FROM relation "
            "WHERE owner_id = %(owner)s AND relation_type = 'related_to' "
            "AND (source_item_id = %(item)s OR target_item_id = %(item)s)"
            ") l ON item.id = l.other "
            "WHERE item.owner_id = %(owner)s AND item.deleted_at IS NULL "
            "ORDER BY l.linked_at DESC, item.id DESC LIMIT %(limit)s OFFSET %(offset)s",
            {"owner": owner_id, "item": item_id, "limit": limit + 1, "offset": offset},
        ).fetchall()
    items = [LinkedItem.model_validate(summary_row(row)) for row in rows[:limit]]
    return LinkPage(items=items, next_offset=offset + limit if len(rows) > limit else None)

"""Mentions in notes (ADR-0046): `[[<item id>|label]]` in a text or note links to that item.

A mention is a directed `relation` row (`mentions`, created by the user) from the item whose
text or note holds it to the item it names. The rows follow the text: they are recomputed
whenever a text item is captured or a note is edited, so deleting the mention from the note
removes the relation. The mentioned item lists the items that mention it ("Erwähnt in …").
"""

import re
from collections.abc import Iterable
from uuid import UUID

import psycopg

from bag.config import Settings
from bag.db import Row, connection
from bag.ids import uuid7
from bag.links import _require_live
from bag.schemas import LinkedItem, LinkPage
from bag.search import SUMMARY_COLUMNS, summary_row

RELATION = "mentions"
# More would be a list, not a note; the rest stays plain text.
MAX_MENTIONS = 100
MENTION = re.compile(
    r"\[\[([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
    r"(?:\|([^\[\]\n]{0,200}))?\]\]"
)


def mentioned_ids(texts: Iterable[str | None]) -> list[UUID]:
    """The distinct item ids mentioned in the texts, in order of first appearance."""
    found: dict[UUID, None] = {}
    for text in texts:
        for match in MENTION.finditer(text or ""):
            found.setdefault(UUID(match.group(1)), None)
            if len(found) >= MAX_MENTIONS:
                return list(found)
    return list(found)


def sync_mentions(
    conn: psycopg.Connection[Row], owner_id: UUID, item_id: UUID, texts: Iterable[str | None]
) -> None:
    """Make the item's `mentions` relations match its text and note, in the caller's
    transaction. Ids of unknown or other owners' items and of the item itself are ignored;
    a trashed target keeps its mention, hidden until it is restored."""
    wanted = [target for target in mentioned_ids(texts) if target != item_id]
    known = {
        row["id"]
        for row in conn.execute(
            "SELECT id FROM item WHERE owner_id = %s AND id = ANY(%s)", (owner_id, wanted)
        ).fetchall()
    }
    targets = [target for target in wanted if target in known]
    conn.execute(
        "DELETE FROM relation WHERE owner_id = %s AND source_item_id = %s "
        "AND relation_type = %s AND NOT (target_item_id = ANY(%s))",
        (owner_id, item_id, RELATION, targets),
    )
    for target in targets:
        conn.execute(
            "INSERT INTO relation (id, owner_id, source_item_id, target_item_id, relation_type, "
            "created_by) VALUES (%s, %s, %s, %s, %s, 'user') "
            "ON CONFLICT (owner_id, source_item_id, target_item_id, relation_type) DO NOTHING",
            (uuid7(), owner_id, item_id, target, RELATION),
        )


def list_mentioned_in(
    settings: Settings, owner_id: UUID, item_id: UUID, *, limit: int, offset: int
) -> LinkPage:
    """Live items whose text or note mentions this live item, newest mention first."""
    with connection(settings) as conn:
        _require_live(conn, owner_id, item_id)
        rows = conn.execute(
            f"SELECT {SUMMARY_COLUMNS}, m.linked_at FROM item JOIN ("
            "SELECT source_item_id AS other, created_at AS linked_at FROM relation "
            "WHERE owner_id = %(owner)s AND target_item_id = %(item)s AND relation_type = %(type)s"
            ") m ON item.id = m.other "
            "WHERE item.owner_id = %(owner)s AND item.deleted_at IS NULL "
            "ORDER BY m.linked_at DESC, item.id DESC LIMIT %(limit)s OFFSET %(offset)s",
            {
                "owner": owner_id,
                "item": item_id,
                "type": RELATION,
                "limit": limit + 1,
                "offset": offset,
            },
        ).fetchall()
    items = [LinkedItem.model_validate(summary_row(row)) for row in rows[:limit]]
    return LinkPage(items=items, next_offset=offset + limit if len(rows) > limit else None)

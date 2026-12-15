"""Wiedervorlage (ADR-0045): remind me of an item at a time; due reminders come first."""

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException

from bag.capture import get_item
from bag.config import Settings
from bag.db import connection
from bag.schemas import ItemResponse, ItemSummary, ReminderPage
from bag.search import SUMMARY_COLUMNS, summary_row

logger = logging.getLogger(__name__)

# Far enough for "Kündigungsfrist in fünf Jahren", near enough to catch a mistyped year.
MAX_AHEAD = timedelta(days=3653)


def set_reminder(
    settings: Settings, owner_id: UUID, item_id: UUID, at: datetime | None
) -> ItemResponse:
    """Set, replace or (with None) clear the reminder; trashed and unknown items are 404.

    A time in the past is allowed: the item is then due at once ("erinnere mich gleich").
    """
    if at is not None and at - datetime.now(UTC) > MAX_AHEAD:
        raise HTTPException(422, "Reminder must be at most ten years ahead")
    with connection(settings) as conn:
        row = conn.execute(
            "UPDATE item SET remind_at = %s, "
            "updated_at = CASE WHEN remind_at IS DISTINCT FROM %s THEN now() ELSE updated_at END "
            "WHERE owner_id = %s AND id = %s AND deleted_at IS NULL RETURNING id",
            (at, at, owner_id, item_id),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Item not found")
    logger.info(
        "reminder_set" if at else "reminder_cleared",
        extra={"item_id": item_id, "owner_id": owner_id},
    )
    return get_item(settings, owner_id, item_id)


def list_reminders(
    settings: Settings, owner_id: UUID, *, due: bool | None, limit: int, offset: int
) -> ReminderPage:
    """Items with a reminder, soonest first: `due=True` only those whose time has come,
    `due=False` only upcoming ones. Trashed items are left out and keep their reminder."""
    condition = {True: "AND remind_at <= now() ", False: "AND remind_at > now() ", None: ""}[due]
    with connection(settings) as conn:
        rows = conn.execute(
            f"SELECT {SUMMARY_COLUMNS} FROM item WHERE owner_id = %s AND remind_at IS NOT NULL "
            f"AND deleted_at IS NULL {condition}ORDER BY remind_at, id LIMIT %s OFFSET %s",
            (owner_id, limit + 1, offset),
        ).fetchall()
    items = [ItemSummary.model_validate(summary_row(row)) for row in rows[:limit]]
    return ReminderPage(items=items, next_offset=offset + limit if len(rows) > limit else None)

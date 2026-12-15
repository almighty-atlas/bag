"""The text of one PDF page, cut at the offsets pdf_text recorded (ADR-0039)."""

from uuid import UUID

from bag.config import Settings
from bag.db import connection
from bag.schemas import PageText

MAX_OFFSET = 999_999_999


def page_text(settings: Settings, owner_id: UUID, item_id: UUID, page: int) -> PageText | None:
    """None when the item is missing, trashed, has no page offsets or no such page."""
    with connection(settings) as conn:
        row = conn.execute(
            "SELECT extracted_text, metadata #> '{pdf_text,page_starts}' AS starts, "
            "metadata #>> '{pdf_text,pages}' AS pages FROM item "
            "WHERE owner_id = %s AND id = %s AND deleted_at IS NULL",
            (owner_id, item_id),
        ).fetchone()
    if row is None or not row["extracted_text"] or not isinstance(row["starts"], list):
        return None
    text: str = row["extracted_text"]
    starts = row["starts"]
    valid = all(type(s) is int and 0 <= s <= min(len(text), MAX_OFFSET) for s in starts)
    if not valid or starts != sorted(starts) or not 1 <= page <= len(starts):
        return None
    end = starts[page] - 1 if page < len(starts) else len(text)
    pages = int(row["pages"]) if (row["pages"] or "").isdigit() else len(starts)
    return PageText(
        page=page, pages=pages, extracted_pages=len(starts), text=text[starts[page - 1] : end]
    )

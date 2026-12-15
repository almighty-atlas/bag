"""Saved searches: a name for a query in the search language (ADR-0038)."""

from uuid import UUID

from bag.config import Settings
from bag.db import connection
from bag.ids import uuid7
from bag.schemas import SavedSearchResponse

COLUMNS = "id, name, query, created_at"


def list_saved(settings: Settings, owner_id: UUID) -> list[SavedSearchResponse]:
    with connection(settings) as conn:
        rows = conn.execute(
            f"SELECT {COLUMNS} FROM saved_search WHERE owner_id = %s ORDER BY lower(name), id",
            (owner_id,),
        ).fetchall()
    return [SavedSearchResponse.model_validate(row) for row in rows]


def create_saved(settings: Settings, owner_id: UUID, name: str, query: str) -> SavedSearchResponse:
    """Raises psycopg.errors.UniqueViolation when the name is taken."""
    with connection(settings) as conn:
        row = conn.execute(
            "INSERT INTO saved_search (id, owner_id, name, query) VALUES (%s, %s, %s, %s) "
            f"RETURNING {COLUMNS}",
            (uuid7(), owner_id, name, query),
        ).fetchone()
    return SavedSearchResponse.model_validate(row)


def update_saved(
    settings: Settings, owner_id: UUID, saved_id: UUID, name: str | None, query: str | None
) -> SavedSearchResponse | None:
    with connection(settings) as conn:
        row = conn.execute(
            "UPDATE saved_search SET name = coalesce(%s, name), query = coalesce(%s, query) "
            f"WHERE owner_id = %s AND id = %s RETURNING {COLUMNS}",
            (name, query, owner_id, saved_id),
        ).fetchone()
    return SavedSearchResponse.model_validate(row) if row else None


def delete_saved(settings: Settings, owner_id: UUID, saved_id: UUID) -> bool:
    with connection(settings) as conn:
        row = conn.execute(
            "DELETE FROM saved_search WHERE owner_id = %s AND id = %s RETURNING id",
            (owner_id, saved_id),
        ).fetchone()
    return row is not None

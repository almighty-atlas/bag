"""When things were captured: day counts for a year and "on this day" (vision F-03)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from bag.config import Settings
from bag.db import connection
from bag.query import zone
from bag.schemas import ItemSummary, OnThisDay, OnThisDayYear, Timeline, TimelineDay, TimelineYear
from bag.search import SUMMARY_COLUMNS, summary_row

# How far back "on this day" looks, and how many items it shows per year.
ON_THIS_DAY_YEARS = 20
ON_THIS_DAY_PER_YEAR = 5


def timeline(settings: Settings, owner_id: UUID, year: int | None, tz: str | None) -> Timeline:
    """Live items per local day of `year` (default: the current one), and items per year."""
    local = zone(tz)
    year = year or datetime.now(local).year
    params = {"owner": owner_id, "tz": local.key, "year": year}
    with connection(settings) as conn:
        days = conn.execute(
            "SELECT (captured_at AT TIME ZONE %(tz)s)::date AS day, count(*) AS n FROM item "
            "WHERE owner_id = %(owner)s AND deleted_at IS NULL "
            "AND captured_at >= make_timestamptz(%(year)s, 1, 1, 0, 0, 0, %(tz)s) "
            "AND captured_at < make_timestamptz(%(year)s + 1, 1, 1, 0, 0, 0, %(tz)s) "
            "GROUP BY day ORDER BY day",
            params,
        ).fetchall()
        years = conn.execute(
            "SELECT extract(year FROM captured_at AT TIME ZONE %(tz)s)::int AS year, "
            "count(*) AS n FROM item WHERE owner_id = %(owner)s AND deleted_at IS NULL "
            "GROUP BY 1 ORDER BY 1",
            params,
        ).fetchall()
    return Timeline(
        year=year,
        time_zone=local.key,
        days=[TimelineDay(date=row["day"], count=row["n"]) for row in days],
        years=[TimelineYear(year=row["year"], count=row["n"]) for row in years],
    )


def on_this_day(settings: Settings, owner_id: UUID, tz: str | None) -> OnThisDay:
    """Items captured on today's day and month in earlier years, newest year first."""
    local = zone(tz)
    today = datetime.now(local).date()
    with connection(settings) as conn:
        rows = conn.execute(
            f"SELECT * FROM (SELECT {SUMMARY_COLUMNS}, "
            "extract(year FROM captured_at AT TIME ZONE %(tz)s)::int AS local_year, "
            "row_number() OVER (PARTITION BY extract(year FROM captured_at AT TIME ZONE %(tz)s) "
            "ORDER BY captured_at DESC, id DESC) AS position FROM item "
            "WHERE owner_id = %(owner)s AND deleted_at IS NULL "
            "AND extract(month FROM captured_at AT TIME ZONE %(tz)s) = %(month)s "
            "AND extract(day FROM captured_at AT TIME ZONE %(tz)s) = %(day)s "
            "AND captured_at < make_timestamptz(%(year)s, 1, 1, 0, 0, 0, %(tz)s) "
            "AND captured_at >= make_timestamptz(%(first)s, 1, 1, 0, 0, 0, %(tz)s)) found "
            "WHERE position <= %(per_year)s ORDER BY local_year DESC, position",
            {
                "owner": owner_id,
                "tz": local.key,
                "month": today.month,
                "day": today.day,
                "year": today.year,
                "first": today.year - ON_THIS_DAY_YEARS,
                "per_year": ON_THIS_DAY_PER_YEAR + 1,
            },
        ).fetchall()
    years: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        row.pop("position")
        years.setdefault(row.pop("local_year"), []).append(row)
    return OnThisDay(
        date=today,
        years=[
            OnThisDayYear(
                year=year,
                date=today.replace(year=year),
                items=[
                    ItemSummary.model_validate(summary_row(row))
                    for row in found[:ON_THIS_DAY_PER_YEAR]
                ],
                more=len(found) > ON_THIS_DAY_PER_YEAR,
            )
            for year, found in years.items()
        ],
    )

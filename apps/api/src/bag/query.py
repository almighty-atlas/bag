"""The search box's small query language (ADR-0038, vision F-01).

    steuer art:pdf tag:2025 site:elster.de vor:2026-01 nach:2025-06 ist:gemerkt hat:notiz

A word `key:value` whose key and value are understood becomes a filter; a leading `-`
negates it. Everything else, including `key:value` words that are not understood, stays
full text exactly as typed, so a URL or `C:\\pfad` is searched, never refused. Parsing is a
total function: any string yields a query, and nothing here raises.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# key → canonical filter name; German first, English and short forms accepted.
KEYS = {
    "art": "kind",
    "kind": "kind",
    "typ": "kind",
    "type": "kind",
    "tag": "tag",
    "sammlung": "collection",
    "collection": "collection",
    "site": "site",
    "seite": "site",
    "domain": "site",
    "vor": "before",
    "before": "before",
    "bis": "before",
    "nach": "after",
    "after": "after",
    "seit": "after",
    "ab": "after",
    "jahr": "year",
    "year": "year",
    # A day reads better as "am:2026-03-14"; it is the same period filter.
    "am": "year",
    "on": "year",
    "datum": "year",
    "date": "year",
    "ist": "is",
    "is": "is",
    "hat": "has",
    "has": "has",
}
# Kind words → (column, value): kinds are item kinds; pdf is a MIME type of file items.
KINDS = {
    "text": ("kind", "text"),
    "notiz": ("kind", "text"),
    "link": ("kind", "url"),
    "url": ("kind", "url"),
    "bild": ("kind", "image"),
    "image": ("kind", "image"),
    "foto": ("kind", "image"),
    "dokument": ("kind", "document"),
    "document": ("kind", "document"),
    "datei": ("kind", "file"),
    "file": ("kind", "file"),
    "pdf": ("mime", "application/pdf"),
    "mail": ("mime", "message/rfc822"),
    "email": ("mime", "message/rfc822"),
    "e-mail": ("mime", "message/rfc822"),
}
IS = {
    "gemerkt": "pinned",
    "pinned": "pinned",
    "merkliste": "pinned",
    # Link watcher (P-02, ADR-0041): saved pages that are gone or strongly changed.
    "offline": "link_broken",
    "kaputt": "link_broken",
    "weg": "link_broken",
    "broken": "link_broken",
    "gone": "link_broken",
    "verändert": "link_changed",
    "veraendert": "link_changed",
    "geändert": "link_changed",
    "changed": "link_changed",
    # Wiedervorlage (O-04, ADR-0045): any reminder, or one whose time has come.
    "wiedervorlage": "reminder",
    "erinnerung": "reminder",
    "reminder": "reminder",
    "fällig": "due",
    "faellig": "due",
    "due": "due",
}
IS_SQL = {
    "pinned": "item.pinned_at IS NOT NULL",
    "reminder": "item.remind_at IS NOT NULL",
    "due": "item.remind_at <= now()",
    "link_broken": (
        "(item.kind = 'url' AND coalesce(item.metadata #>> '{link_check,status}', '') "
        "IN ('gone', 'unreachable'))"
    ),
    "link_changed": (
        "(item.kind = 'url' AND coalesce(item.metadata #>> '{link_check,status}', '') = 'changed')"
    ),
}
HAS = {
    "notiz": "note",
    "note": "note",
    "tag": "tags",
    "tags": "tags",
    "sammlung": "collections",
    "collection": "collections",
    "link": "links",
    "links": "links",
    "verknüpfung": "links",
}
_TOKEN = re.compile(r'(-?)([^\s:"]+):(?:"([^"]*)"|([^\s"]\S*))|"[^"]*"?|\S+')
_DATE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")
_SITE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z0-9-]{1,63}$")
MAX_FILTERS = 20


@dataclass(frozen=True)
class Filter:
    name: str  # kind, mime, tag, collection, site, after, before, is, has
    value: str
    negated: bool = False
    # Period boundaries for dates: [start, end) in the caller's time zone.
    start: datetime | None = None
    end: datetime | None = None
    token: str = ""  # the words as typed, for display and removal


@dataclass
class ParsedQuery:
    text: str
    filters: list[Filter] = field(default_factory=list)


def _period(value: str, zone: ZoneInfo) -> tuple[datetime, datetime] | None:
    match = _DATE.match(value)
    if not match:
        return None
    year, month, day = (int(part) if part else None for part in match.groups())
    assert year is not None
    try:
        if day is not None and month is not None:
            first = date(year, month, day)
            last = first + timedelta(days=1)
        elif month is not None:
            first = date(year, month, 1)
            last = date(year + (month == 12), month % 12 + 1, 1)
        else:
            first, last = date(year, 1, 1), date(year + 1, 1, 1)
    except ValueError:
        return None
    if not 1900 <= year <= 9998:
        return None
    start = datetime(first.year, first.month, first.day, tzinfo=zone)
    end = datetime(last.year, last.month, last.day, tzinfo=zone)
    return start, end


def zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name) if name else ZoneInfo("UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _filter(negated: bool, key: str, value: str, token: str, tz: ZoneInfo) -> Filter | None:
    name = KEYS.get(key.lower())
    value = value.strip()
    if name is None or not value or "\x00" in value or len(value) > 200:
        return None
    lowered = value.lower()
    if name == "kind":
        if lowered not in KINDS:
            return None
        column, mapped = KINDS[lowered]
        return Filter(column, mapped, negated, token=token)
    if name in {"tag", "collection"}:
        return Filter(name, value, negated, token=token)
    if name == "site":
        host = lowered.removeprefix("www.").rstrip(".")
        return Filter("site", host, negated, token=token) if _SITE.match(host) else None
    if name in {"before", "after", "year"}:
        period = _period(value, tz)
        if period is None:
            return None
        start, end = period
        if name == "before":
            return Filter("before", value, negated, end=start, token=token)
        if name == "after":
            return Filter("after", value, negated, start=start, token=token)
        return Filter("year", value, negated, start=start, end=end, token=token)
    if name == "is" and lowered in IS:
        return Filter("is", IS[lowered], negated, token=token)
    if name == "has" and lowered in HAS:
        return Filter("has", HAS[lowered], negated, token=token)
    return None


def parse(q: str, time_zone: str | None = None) -> ParsedQuery:
    tz = zone(time_zone)
    words: list[str] = []
    filters: list[Filter] = []
    for match in _TOKEN.finditer(q):
        token = match.group(0)
        if match.group(2) is not None and len(filters) < MAX_FILTERS:
            value = match.group(3) if match.group(3) is not None else match.group(4)
            parsed = _filter(match.group(1) == "-", match.group(2), value or "", token, tz)
            if parsed is not None:
                filters.append(parsed)
                continue
        words.append(token)
    return ParsedQuery(" ".join(words), filters)


# The host of a saved link without "www.", lowercased; NULL for items without a URL.
SITE_SQL = (
    "regexp_replace(lower(substring(item.source_url "
    "from '^[A-Za-z][A-Za-z0-9+.-]*://(?:[^/?#@]*@)?([^/?#:]+)')), '^www\\.', '')"
)
_LINKS = {
    "tags": "item_tag l WHERE l.owner_id = item.owner_id AND l.item_id = item.id",
    "collections": "item_collection l WHERE l.owner_id = item.owner_id AND l.item_id = item.id",
    "links": (
        "relation l WHERE l.owner_id = item.owner_id AND l.relation_type = 'related_to' "
        "AND item.id IN (l.source_item_id, l.target_item_id)"
    ),
}


def filter_sql(filters: list[Filter], params: dict[str, object]) -> list[str]:
    """SQL clauses (on `item`) for parsed filters; values go into params, never into SQL."""
    clauses = []
    for index, f in enumerate(filters):
        key = f"qf_{index}"
        if f.name in {"kind", "mime"}:
            column = "item.kind" if f.name == "kind" else "coalesce(item.mime_type, '')"
            clause = f"{column} = %({key})s"
            params[key] = f.value
        elif f.name in {"tag", "collection"}:
            table, link, column = (
                ("tag", "item_tag", "tag_id")
                if f.name == "tag"
                else ("collection", "item_collection", "collection_id")
            )
            clause = (
                f"EXISTS (SELECT 1 FROM {link} l JOIN {table} n ON (n.owner_id = l.owner_id "
                f"AND n.id = l.{column}) WHERE l.owner_id = item.owner_id AND l.item_id = item.id "
                f"AND lower(n.name) = lower(%({key})s))"
            )
            params[key] = f.value
        elif f.name == "site":
            clause = (
                f"(coalesce({SITE_SQL}, '') = %({key})s "
                f"OR coalesce({SITE_SQL}, '') LIKE '%%.' || %({key}_like)s)"
            )
            params[key] = f.value
            params[f"{key}_like"] = re.sub(r"([\\%_])", r"\\\1", f.value)
        elif f.name == "before":
            clause = f"item.captured_at < %({key})s"
            params[key] = f.end
        elif f.name == "after":
            clause = f"item.captured_at >= %({key})s"
            params[key] = f.start
        elif f.name == "year":
            clause = f"(item.captured_at >= %({key}_start)s AND item.captured_at < %({key}_end)s)"
            params[f"{key}_start"] = f.start
            params[f"{key}_end"] = f.end
        elif f.name == "is":
            clause = IS_SQL[f.value]
        elif f.value == "note":
            clause = "coalesce(btrim(item.user_note), '') <> ''"
        else:
            clause = f"EXISTS (SELECT 1 FROM {_LINKS[f.value]})"
        clauses.append(f"NOT ({clause})" if f.negated else clause)
    return clauses

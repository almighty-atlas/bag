"""Link watcher (vision P-02, ADR-0041): are saved pages still there, and still the same?

Saved links are fetched again rarely and politely, under the same SSRF policy, size and
time limits as `url_fetch` (ADR-0015). The result is a small status in
`item.metadata.link_check`; the stored snapshot and extracted text are never replaced, so
the Bag keeps the version that was saved even when the page is gone.
"""

import html
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from urllib.parse import urlsplit
from uuid import UUID

from psycopg.types.json import Jsonb

from bag.config import Settings
from bag.db import connection
from bag.fetch import Blocked, HttpStatusError, TextExtractor, UrlFetcher, clean_text
from bag.processing import ProcessorError

logger = logging.getLogger("bag.linkcheck")

# A page whose words overlap the saved text less than this counts as strongly changed.
CHANGED_BELOW: Final = 0.5
# Words compared per page; pages differ in boilerplate, so the bag of words is enough.
MAX_WORDS: Final = 5000
# Transient failures (timeouts, 5xx, refused connections, 403/429 bot walls) in a row
# before a page counts as unreachable.
UNREACHABLE_AFTER: Final = 3
GONE_STATUSES: Final = frozenset({404, 410})
STATUSES: Final = ("ok", "changed", "gone", "unreachable", "failing", "skipped")
TEXT_TYPES: Final = frozenset({"text/html", "application/xhtml+xml", "text/plain"})

_WORD = re.compile(r"\w{3,}")


def words(text: str | None) -> set[str]:
    if not text:
        return set()
    return set(_WORD.findall(text.lower())[:MAX_WORDS])


def similarity(saved: str | None, current: str | None) -> float | None:
    """Overlap (Jaccard) of the two texts' words; None when there is nothing to compare."""
    before = words(saved)
    if not before:
        return None
    after = words(current)
    return round(len(before & after) / len(before | after), 3)


def page_text(body: bytes, mime_type: str, charset: str | None) -> str | None:
    if mime_type not in TEXT_TYPES:
        return None
    text = body.decode(charset or "utf-8", errors="replace")
    if mime_type == "text/plain":
        return clean_text(text)
    parser = TextExtractor()
    parser.feed(text)
    parser.close()
    return clean_text(html.unescape("".join(parser.text)))


@dataclass(frozen=True)
class Candidate:
    id: UUID
    owner_id: UUID
    url: str
    saved_text: str | None
    previous: dict[str, Any]


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def check(fetcher: UrlFetcher, candidate: Candidate) -> dict[str, Any]:
    """One check; returns the new `link_check` metadata."""
    previous = candidate.previous
    failures = int(previous.get("failures") or 0) if isinstance(previous, dict) else 0
    result: dict[str, Any] = {"checked_at": _now()}
    try:
        fetched = fetcher.fetch(candidate.url)
    except Blocked:
        return {**result, "status": "skipped"}
    except HttpStatusError as exc:
        result["http_status"] = exc.status
        if exc.status in GONE_STATUSES:
            return {**result, "status": "gone", **_since(previous, "gone", result)}
        return _failed(previous, failures, result)
    except ProcessorError:
        return _failed(previous, failures, result)
    result["http_status"] = fetched.status
    if fetched.url != candidate.url:
        result["final_url"] = fetched.url[:2048]
    # Only text pages are compared; a PDF or image link that answers counts as ok.
    score = (
        similarity(
            candidate.saved_text, page_text(fetched.body, fetched.mime_type, fetched.charset)
        )
        if fetched.mime_type in TEXT_TYPES
        else None
    )
    if score is not None:
        result["similarity"] = score
    status = "changed" if score is not None and score < CHANGED_BELOW else "ok"
    return {**result, "status": status, **_since(previous, status, result)}


def _failed(previous: dict[str, Any], failures: int, result: dict[str, Any]) -> dict[str, Any]:
    failures += 1
    status = "unreachable" if failures >= UNREACHABLE_AFTER else "failing"
    return {**result, "status": status, "failures": failures, **_since(previous, status, result)}


def _since(previous: dict[str, Any], status: str, result: dict[str, Any]) -> dict[str, str]:
    """When the page first showed this status; kept while it stays the same."""
    if previous.get("status") == status and isinstance(previous.get("since"), str):
        return {"since": previous["since"]}
    if status == "unreachable" and isinstance(previous.get("failing_since"), str):
        return {"since": previous["failing_since"]}
    if status == "failing":
        start = previous.get("failing_since") if previous.get("status") == "failing" else None
        return {"failing_since": start if isinstance(start, str) else result["checked_at"]}
    return {"since": result["checked_at"]}


# The last check, else the fetch at capture, else the capture time; a malformed time (an
# imported export, say) falls back to the capture time instead of failing the query.
_LAST = "coalesce(metadata #>> '{link_check,checked_at}', metadata #>> '{url_fetch,fetched_at}')"
DUE_SQL = (
    f"coalesce(CASE WHEN {_LAST} ~ '^\\d{{4}}-\\d\\d-\\d\\dT\\d\\d:\\d\\d:\\d\\dZ$' "
    f"THEN ({_LAST})::timestamptz END, captured_at)"
)


def due(settings: Settings, limit: int, now: datetime | None = None) -> list[Candidate]:
    """Live saved links not checked (or fetched) for `link_check_days`, oldest first."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=settings.link_check_days)
    with connection(settings) as conn:
        rows = conn.execute(
            "SELECT id, owner_id, content, extracted_text, "
            "coalesce(metadata->'link_check', '{}'::jsonb) AS previous FROM item "
            "WHERE kind = 'url' AND deleted_at IS NULL AND content IS NOT NULL "
            f"AND {DUE_SQL} < %s ORDER BY {DUE_SQL}, id LIMIT %s",
            (cutoff, limit),
        ).fetchall()
    return [
        Candidate(
            row["id"],
            row["owner_id"],
            row["content"],
            row["extracted_text"],
            row["previous"] if isinstance(row["previous"], dict) else {},
        )
        for row in rows
    ]


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def check_links(
    settings: Settings,
    fetcher: UrlFetcher | None = None,
    *,
    limit: int | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, int]:
    """Check up to `limit` due links, one per host, pausing between requests.

    Returns counts per status, plus `checked`. Nothing runs when fetching is disabled or
    the watcher is off (`link_check_days` 0).
    """
    counts = dict.fromkeys(("checked", *STATUSES), 0)
    if not settings.fetch_urls or settings.link_check_days <= 0:
        return counts
    fetcher = (fetcher or UrlFetcher()).with_settings(settings)
    batch = limit or settings.link_check_batch
    # Read more than the batch, so links of a host already visited do not starve the rest.
    candidates = due(settings, batch * 4)
    hosts: set[str] = set()
    for candidate in candidates:
        if counts["checked"] >= batch:
            break
        host = _host(candidate.url)
        if host in hosts:
            continue
        if counts["checked"]:
            sleep(settings.link_check_delay_seconds)
        hosts.add(host)
        result = check(fetcher, candidate)
        with connection(settings) as conn:
            # Not a user edit: updated_at stays, so the feed order does not change.
            conn.execute(
                "UPDATE item SET metadata = jsonb_set(metadata, '{link_check}', %s) "
                "WHERE owner_id = %s AND id = %s AND deleted_at IS NULL",
                (Jsonb(result), candidate.owner_id, candidate.id),
            )
        counts["checked"] += 1
        counts[result["status"]] += 1
    logger.info("links_checked", extra={key: value for key, value in counts.items() if value})
    return counts

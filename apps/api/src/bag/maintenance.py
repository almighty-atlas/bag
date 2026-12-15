import logging
import threading
import time
from datetime import timedelta
from uuid import UUID

import psycopg

from bag.config import Settings
from bag.db import Row, connection
from bag.fsck import check as fsck_check
from bag.linkcheck import check_links
from bag.storage import FileSystemStorage, StoredObject

logger = logging.getLogger("bag.maintenance")

GC_BATCH = 500
# Child rows first; every statement is owner-scoped.
PURGE_ORDER = (
    "DELETE FROM job WHERE owner_id = %(owner)s AND item_id = %(item)s",
    "DELETE FROM processing_run WHERE owner_id = %(owner)s AND item_id = %(item)s",
    "DELETE FROM relation WHERE owner_id = %(owner)s "
    "AND (source_item_id = %(item)s OR target_item_id = %(item)s)",
    "DELETE FROM item_tag WHERE owner_id = %(owner)s AND item_id = %(item)s",
    "DELETE FROM item_collection WHERE owner_id = %(owner)s AND item_id = %(item)s",
    "DELETE FROM blob WHERE owner_id = %(owner)s AND item_id = %(item)s",
    "DELETE FROM item WHERE owner_id = %(owner)s AND id = %(item)s",
)


def _owners(conn: psycopg.Connection[Row], owner_id: UUID | None) -> list[UUID]:
    if owner_id is not None:
        return [owner_id]
    return [row["id"] for row in conn.execute('SELECT id FROM "user" ORDER BY id').fetchall()]


def purge_items(
    settings: Settings,
    *,
    retention: timedelta | None = None,
    owner_id: UUID | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Hard-delete trashed items older than the retention, one transaction each."""
    retention = timedelta(days=settings.trash_retention_days) if retention is None else retention
    with connection(settings) as conn:
        expired = [
            (owner, row["id"])
            for owner in _owners(conn, owner_id)
            for row in conn.execute(
                "SELECT id FROM item WHERE owner_id = %s AND deleted_at IS NOT NULL "
                "AND deleted_at <= now() - %s ORDER BY id",
                (owner, retention),
            ).fetchall()
        ]
    # Finished queue entries are history only; runs keep the visible state.
    with connection(settings) as conn:
        pruned = 0
        for owner in _owners(conn, owner_id):
            query = (
                "SELECT count(*) AS n FROM job WHERE owner_id = %s "
                "AND status IN ('succeeded', 'failed') AND updated_at <= now() - %s"
            )
            if not dry_run:
                query = (
                    "WITH gone AS (DELETE FROM job WHERE owner_id = %s "
                    "AND status IN ('succeeded', 'failed') AND updated_at <= now() - %s "
                    "RETURNING 1) SELECT count(*) AS n FROM gone"
                )
            row = conn.execute(
                query, (owner, timedelta(days=settings.job_retention_days))
            ).fetchone()
            pruned += int(row["n"]) if row else 0
    purged = 0
    for owner, item_id in expired:
        if dry_run:
            continue
        with connection(settings) as conn:
            # Re-check under the row lock: a restore may have raced the listing.
            row = conn.execute(
                "SELECT id FROM item WHERE owner_id = %s AND id = %s AND deleted_at IS NOT NULL "
                "AND deleted_at <= now() - %s FOR UPDATE",
                (owner, item_id, retention),
            ).fetchone()
            if row is None:
                continue
            for statement in PURGE_ORDER:
                conn.execute(statement, {"owner": owner, "item": item_id})
        purged += 1
        logger.info("item_purged", extra={"item_id": item_id, "owner_id": owner})
    return {"expired": len(expired), "purged": purged, "jobs_pruned": pruned}


def _unreferenced(
    conn: psycopg.Connection[Row], candidates: list[StoredObject]
) -> list[StoredObject]:
    keys = [obj.storage_key for obj in candidates if obj.storage_key is not None]
    referenced = {
        row["storage_key"]
        for row in conn.execute(
            # Deliberately across all owners: physical objects are shared.
            "SELECT DISTINCT storage_key FROM blob WHERE storage_key = ANY(%s)",
            (keys,),
        ).fetchall()
    }
    return [obj for obj in candidates if obj.storage_key not in referenced]


def collect_garbage(
    settings: Settings,
    storage: FileSystemStorage,
    *,
    min_age: timedelta = timedelta(hours=1),
    dry_run: bool = False,
) -> dict[str, int]:
    """Remove unreferenced objects and crash-left temporaries.

    Candidates are gathered without locks, then deleted in bounded batches while
    holding every owner's capture lock and re-checking references, so a capture
    that publishes or reuses an object can never lose it.
    """
    cutoff = time.time() - min_age.total_seconds()
    candidates = [obj for obj in storage.scan() if obj.modified_at <= cutoff]
    result = {"scanned": len(candidates), "removed": 0, "freed_bytes": 0, "kept": 0}
    for start in range(0, len(candidates), GC_BATCH):
        batch = candidates[start : start + GC_BATCH]
        with connection(settings) as conn:
            # Waiting for a large upload to commit may exceed the default statement timeout.
            conn.execute("SET LOCAL statement_timeout = 0")
            conn.execute('SELECT id FROM "user" ORDER BY id FOR UPDATE')
            doomed = _unreferenced(conn, batch)
            result["kept"] += len(batch) - len(doomed)
            for obj in doomed:
                if not dry_run:
                    storage.remove(obj)
                result["removed"] += 1
                result["freed_bytes"] += obj.size_bytes
    logger.info("storage_collected")
    return result


class MaintenanceLoop:
    """Runs purge, garbage collection and a sampled fsck inside the worker."""

    def __init__(self, settings: Settings, storage: FileSystemStorage) -> None:
        self.settings = settings
        self.storage = storage

    def run_once(self) -> dict[str, int]:
        purged = purge_items(self.settings)
        collected = collect_garbage(self.settings, self.storage)
        result = {**purged, **collected}
        logger.info(
            "maintenance_completed",
            extra={"purged": result["purged"], "removed": result["removed"]},
        )
        # The link watcher (P-02) is network I/O and may fail; it never stops maintenance.
        try:
            checked = check_links(self.settings)
        except Exception:  # noqa: BLE001
            logger.error("link_check_failed")
        else:
            result["links_checked"] = checked["checked"]
        if self.settings.fsck_sample > 0:
            # Status and per-check counts are logged, never content; a failed check
            # never stops maintenance.
            try:
                report = fsck_check(self.settings, self.storage, sample=self.settings.fsck_sample)
            except Exception:  # noqa: BLE001
                logger.error("fsck_failed")
            else:
                result["fsck_exit_code"] = report.exit_code
                log = logger.info if report.status == "ok" else logger.warning
                log("fsck_completed", extra={"status": report.status})
                for finding in report.findings:
                    logger.warning(
                        "fsck_finding", extra={"check": finding.check, "count": finding.count}
                    )
        return result

    def run_forever(self, stop: threading.Event) -> None:
        interval = self.settings.maintenance_interval_hours * 3600
        if interval <= 0:
            return
        # The first run waits a full interval: a fresh start should serve captures first.
        while not stop.wait(interval):
            try:
                self.run_once()
            except Exception:  # noqa: BLE001 - maintenance must never take the worker down
                logger.error("maintenance_failed")

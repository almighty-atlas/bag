"""Integrity check (vision V-01): find damage before the next read does.

Reports only; nothing is repaired or removed. Repair is restore (`bag import` or the
backup), unreferenced objects go through `bag gc`, stuck processing through
`bag reprocess`. Findings name storage keys, item IDs and counts, never content.
"""

import hashlib
import logging
import math
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from bag.config import Settings
from bag.db import connection
from bag.storage import FileSystemStorage, chunks

logger = logging.getLogger("bag.fsck")

Severity = Literal["warning", "critical"]
EXIT_CODES = {"ok": 0, "warning": 1, "critical": 2}
# Bounded detail per check: a disk that lost everything must not produce a giant report.
MAX_EXAMPLES = 20
PREFIX_SPACE = 16**4  # sampling works on the first four hex digits of a SHA-256


@dataclass
class Finding:
    severity: Severity
    check: str
    message: str
    count: int
    examples: list[str] = field(default_factory=list)


@dataclass
class FsckReport:
    sample: float
    sample_offset: float
    checked: dict[str, int] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)

    @property
    def status(self) -> str:
        severities = {finding.severity for finding in self.findings}
        if "critical" in severities:
            return "critical"
        return "warning" if severities else "ok"

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.status]

    def add(self, severity: Severity, check: str, message: str, examples: list[str]) -> None:
        if examples:
            self.findings.append(
                Finding(severity, check, message, len(examples), examples[:MAX_EXAMPLES])
            )

    def as_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "sample": self.sample,
            "sample_offset": self.sample_offset,
            "checked": self.checked,
            "findings": [asdict(finding) for finding in self.findings],
        }


def _width(sample: float) -> int:
    """Prefixes per window, rounded up so that consecutive windows never leave a gap."""
    return min(PREFIX_SPACE, math.ceil(sample * PREFIX_SPACE))


def default_offset(sample: float, today: datetime | None = None) -> float:
    """Where today's sample window starts: consecutive days walk the whole hash space.

    With `sample=0.1`, ten consecutive daily runs together verify every object.
    """
    if sample >= 1:
        return 0.0
    day = (today or datetime.now(UTC)).date().toordinal()
    return (day * _width(sample)) % PREFIX_SPACE / PREFIX_SPACE


def in_sample(digest: str, sample: float, offset: float) -> bool:
    """Deterministic by hash prefix: the window [offset, offset + sample) wraps around."""
    if sample >= 1:
        return True
    start = round(offset * PREFIX_SPACE) % PREFIX_SPACE
    return (int(digest[:4], 16) - start) % PREFIX_SPACE < _width(sample)


def _hash_file(storage: FileSystemStorage, key: str) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with (storage.root / key).open("rb") as source:
        for data in chunks(source):
            digest.update(data)
            size += len(data)
    return digest.hexdigest(), size


def check(
    settings: Settings,
    storage: FileSystemStorage,
    *,
    sample: float = 1.0,
    sample_offset: float | None = None,
    owner_id: UUID | None = None,
    min_age: timedelta = timedelta(hours=1),
    stuck_leases: int = 3,
) -> FsckReport:
    """Check references, object contents, orphans, the queue and the search columns.

    `sample` limits only the expensive content check (re-hashing objects); every other
    check always covers everything. With `owner_id` the checks are limited to that
    owner's rows, and the storage-wide orphan scan is skipped because objects are shared.
    """
    if not 0 < sample <= 1:
        raise ValueError("sample must be in (0, 1]")
    offset = default_offset(sample) if sample_offset is None else sample_offset % 1.0
    report = FsckReport(sample=sample, sample_offset=round(offset, 6))
    with connection(settings) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        blobs = conn.execute(
            "SELECT storage_key, sha256, array_agg(DISTINCT size_bytes) AS sizes, "
            "count(*) AS refs FROM blob WHERE (%s::uuid IS NULL OR owner_id = %s) "
            "GROUP BY storage_key, sha256 ORDER BY storage_key",
            (owner_id, owner_id),
        ).fetchall()
        referenced = (
            {row["storage_key"] for row in conn.execute("SELECT DISTINCT storage_key FROM blob")}
            if owner_id is None
            else set()
        )
        stuck = conn.execute(
            "SELECT id FROM job WHERE status = 'running' "
            "AND lease_expires_at < now() - make_interval(secs => %s) "
            "AND (%s::uuid IS NULL OR owner_id = %s) ORDER BY id",
            (settings.job_lease_seconds * stuck_leases, owner_id, owner_id),
        ).fetchall()
        orphaned_runs = conn.execute(
            "SELECT DISTINCT r.item_id FROM processing_run r JOIN item i "
            "ON (i.owner_id = r.owner_id AND i.id = r.item_id) "
            "WHERE r.status IN ('pending', 'running') AND i.deleted_at IS NULL "
            "AND (%s::uuid IS NULL OR r.owner_id = %s) AND NOT EXISTS ("
            "SELECT 1 FROM job j WHERE j.owner_id = r.owner_id AND j.item_id = r.item_id "
            "AND j.processor = r.processor AND j.status IN ('queued', 'running')) "
            "ORDER BY r.item_id",
            (owner_id, owner_id),
        ).fetchall()
        unsearchable = conn.execute(
            "SELECT id FROM item WHERE deleted_at IS NULL "
            "AND (%s::uuid IS NULL OR owner_id = %s) "
            "AND (search_vector IS NULL OR search_vector = ''::tsvector) "
            "AND concat_ws(' ', title, content, extracted_text, user_note, source_url, "
            "original_filename) ~ '[[:alnum:]]' ORDER BY id",
            (owner_id, owner_id),
        ).fetchall()
        items = conn.execute(
            "SELECT count(*) AS n FROM item WHERE (%s::uuid IS NULL OR owner_id = %s)",
            (owner_id, owner_id),
        ).fetchone()

    missing: list[str] = []
    corrupt: list[str] = []
    inconsistent: list[str] = []
    hashed = 0
    for row in blobs:
        key, digest, sizes = row["storage_key"], row["sha256"], row["sizes"]
        if len(sizes) != 1:
            inconsistent.append(key)
        path = storage.root / key
        if not path.is_file():
            missing.append(key)
            continue
        if not in_sample(digest, sample, offset):
            continue
        hashed += 1
        try:
            actual, size = _hash_file(storage, key)
        except OSError:
            corrupt.append(key)
            continue
        if actual != digest or size not in sizes:
            corrupt.append(key)
    report.add(
        "critical", "missing_object", "Referenced objects are missing from storage.", missing
    )
    report.add(
        "critical",
        "corrupt_object",
        "Objects no longer match their SHA-256 or size; restore them from a backup.",
        corrupt,
    )
    report.add(
        "critical",
        "inconsistent_blob",
        "Blob rows disagree about the size of the same object.",
        inconsistent,
    )

    orphans: list[str] = []
    leftovers: list[str] = []
    scanned = 0
    if owner_id is None:
        cutoff = datetime.now(UTC).timestamp() - min_age.total_seconds()
        for obj in storage.scan():
            scanned += 1
            if obj.modified_at > cutoff:
                continue  # possibly an upload that has not committed yet
            if obj.storage_key is None:
                leftovers.append(obj.path.name)
            elif obj.storage_key not in referenced:
                orphans.append(obj.storage_key)
    report.add(
        "warning",
        "unreferenced_object",
        "Objects no item references; `bag gc` removes them.",
        orphans,
    )
    report.add(
        "warning",
        "upload_leftover",
        "Temporary upload files from an interrupted capture; `bag gc` removes them.",
        leftovers,
    )
    report.add(
        "warning",
        "stuck_job",
        f"Running jobs whose lease expired more than {stuck_leases} leases ago; "
        "is a worker running?",
        [str(row["id"]) for row in stuck],
    )
    report.add(
        "warning",
        "run_without_job",
        "Items wait for processing that no job will do; run `bag reprocess --scope all`.",
        [str(row["item_id"]) for row in orphaned_runs],
    )
    report.add(
        "warning",
        "empty_search_vector",
        "Items with text have no search terms; edit or reprocess them to re-index.",
        [str(row["id"]) for row in unsearchable],
    )
    report.checked = {
        "objects": len(blobs),
        "objects_hashed": hashed,
        "storage_entries": scanned,
        "items": int(items["n"]) if items else 0,
    }
    logger.info("fsck_completed", extra={"status": report.status})
    for finding in report.findings:
        logger.warning("fsck_finding", extra={"check": finding.check, "count": finding.count})
    return report

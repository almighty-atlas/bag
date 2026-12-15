# ADR-0032: `bag fsck` reports and never repairs

**Status:** accepted
**Date:** 2026-12-15

## Context

Originals are verified on every read (`open_verified`), so silent damage on disk is only
noticed when someone downloads or exports the object, possibly years later. Vision V-01
(issue #30) asks for a scrub that finds missing or rotten objects early, plus the queue and
search inconsistencies that leave items stuck or unfindable. A full re-hash of a large store
is expensive, and an automatic "fix" could destroy the last copy of evidence.

## Decision

`bag fsck` (`fsck.py`) only reports. It checks that every referenced object exists, re-hashes
a deterministic sample of them (`--sample`, by the first four hex digits of the SHA-256; the
default window moves with the date so ten daily runs at 0.1 cover everything), lists
unreferenced objects and `.upload-*` leftovers older than `--min-age-hours`, running jobs
whose lease expired more than three leases ago, pending runs without an active job, and live
items with text but an empty search vector. Exit codes: 0 ok, 1 warnings, 2 critical
(missing, corrupt or inconsistent objects), 3 the check could not complete. `--owner` limits
the rows and skips the storage-wide orphan scan. The worker's maintenance loop runs it after
purge and gc with `BAG_FSCK_SAMPLE` (default 0.1, 0 disables) and logs the status and one
line per finding (check name and count, never content).

## Consequences

Repair stays explicit: restore objects from a backup or export, `bag gc` for orphans,
`bag reprocess` for stuck processing. Results are logs and exit codes for now; a stored run
history for a health page (vision V-07) needs its own table later. A full check reads every
object once, so large stores should use a sample in routine runs.

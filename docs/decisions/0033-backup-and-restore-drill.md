# ADR-0033: Backup as dump plus storage archive, proven by a restore drill

**Status:** accepted
**Date:** 2026-12-15

## Context

The README described a manual backup (stop API and worker, `pg_dump -Fc`, `tar` of the
storage volume), but nothing proved that such a backup restores. Vision V-02 (issue #33)
asks for a tested path "server dead → everything back" and an automatic restore drill.
Two formats exist: the database dump plus storage archive (complete, fast to restore,
needs the same major software) and `bag export` (ADR-0014; application-neutral, readable
without Bag of Holding, but without tokens, sessions and queue).

## Decision

The primary backup is the dump plus storage archive, taken together while API and worker
are stopped, by `scripts/backup.sh <root>`: it writes `bag-backup-<UTC timestamp>/` with
`bag.dump`, `bag-storage.tar`, `counts.json` (row counts per table, distinct objects, schema
revision; `scripts/backup-counts.sql`) and `SHA256SUMS`, mode 700, and restarts API and
worker even when a step fails. It never deletes anything; retention, encryption and the
off-site copy are left to the operator's tool (restic or borg on the backup directory are
recommended) so that no secret has to live in this repository or its scripts.
`bag export` stays the second, portable copy; its round trip is proven by
`tests/test_export_scale.py` (vision Q-01).

`scripts/restore-drill.sh <backup>` verifies the checksums, restores into a disposable
Compose project with its own name, ports and volumes, runs `bag migrate`, a full
`bag fsck --sample 1` (critical findings fail the drill, warnings do not), compares the row
counts with `counts.json` and downloads three random originals through the API with a
throwaway token, comparing their SHA-256. CI runs backup and drill against the e2e stack
(`scripts/e2e.sh --backup`); on the server the owner schedules both (e.g. backup nightly,
drill monthly).

## Consequences

A backup is only trusted once a drill has passed on it. The drill needs disk space for a
second copy and the API image of the same version. Restoring the newest dump into an older
image is not supported; `bag migrate` upgrades older dumps. Results are printed and exit
codes; storing them for a health page (vision V-07) is later work.

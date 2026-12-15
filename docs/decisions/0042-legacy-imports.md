# ADR-0042: Imports from other apps

**Status:** accepted
**Date:** 2026-12-15

## Context

Vision C-09 (issue #47): the Bag becomes *the* bag only once the old collections are in
it: browser bookmarks, Pocket, Raindrop and Instapaper, Google Keep, Evernote, Obsidian and
Markdown folders, Apple Notes exports and Telegram "Saved Messages". The Bag's own export
and import (ADR-0019) stays separate: it restores a Bag; this reads foreign formats.

## Decision

- **One command:** `bag import --from FORMAT PATH [--owner UUID] [--dry-run]`, run on the
  server. Formats: `bookmarks` (Netscape bookmark HTML from every browser), `pocket` (CSV,
  or the older HTML), `raindrop` (CSV), `instapaper` (CSV), `keep` (the Takeout `Keep`
  folder), `evernote` (`.enex`), `markdown` / `obsidian` / `apple-notes` (a folder of
  `.md`, `.txt` and `.html` notes) and `telegram` (Telegram Desktop's `result.json`).
  `--dry-run` only counts. No web upload for now: exports are large and one-time, and the
  server CLI already has the storage and owner.
- **Ordinary captures:** each entry goes through the normal capture path (links, text,
  files), so it is stored, deduplicated by content hash, scheduled for processing and
  searchable like any capture. Links are fetched by `url_fetch` once, one job after the
  other, as if they had been saved now.
- **Original date and source:** `captured_at` is the date in the export (bookmark added,
  note created, message sent; file time for plain files), `created_at` the import time
  (spec §4.2). `source` is `import:<format>`; the item detail says "importiert aus …".
  Titles, tags (labels, inline `#tags`, front matter) and one collection (the bookmark or
  note folder) are set as the user's own; descriptions, highlights and "forwarded from"
  become the note (`user_note`).
- **Idempotent:** the client capture ID is a UUIDv5 of format and source key (bookmark URL,
  Raindrop ID, Keep file name, Telegram message ID, note path, a hash of an Evernote
  note), so a second run, or a run after an interruption, creates nothing twice. The three
  folder formats share their keys.
- **Attachments** (Keep, Evernote, Telegram) become file items of their own with the
  note's tags, linked to their note (ADR-0030).
- **Untrusted input:** an export is data from elsewhere. Referenced files must be regular
  files inside the export folder: no `..`, absolute paths or symlinks. Folder walks skip
  hidden folders and never follow links. ENEX files with entity declarations are refused
  before parsing and the DTD is never fetched; nothing is fetched to read any export.
  Every value passes the normal capture validation; invalid entries (a `javascript:`
  bookmark, say) are counted and the first 20 are named. Size limits: 512 MiB per export
  file, 5 MiB per text note, `BAG_MAX_UPLOAD_BYTES` per attachment. The report holds
  counts and keys, never content.

## Consequences

- A large bookmark import schedules one fetch per link; they run one at a time and can
  take hours for thousands of links. Dead links simply end as failed or skipped fetches,
  and the link watcher (ADR-0041) checks them later.
- Apple Notes has no built-in bulk export; the importer reads the HTML, Markdown or text
  files that export tools produce.
- Formats change; each parser is small and tested with a sample, and an unreadable export
  is refused with a message rather than half-imported.

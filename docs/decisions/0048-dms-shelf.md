# ADR-0048: Linux Shared Shelf as a DMS widget over bagc

**Status:** accepted (prototype, to be validated on the owner's Niri/DMS machine)
**Date:** 2026-12-15

## Context

Vision C-02 and Shared Shelf slice A (ADR-0020, `docs/concepts/shared-shelf.md`): on Niri with
DankMaterialShell (DMS), dropping a file, link or text onto a small shell surface should save
it durably to the Bag, and recent items should be at hand. The owner approved C-02 on
2026-12-15 and tests it on their own machine; agents cannot run Wayland or DMS here.

DMS plugins are QML (Quickshell). A widget plugin gets a bar pill, an optional popout, and a
built-in drop target on the pill (`pillDropAction`). QML has XMLHttpRequest but no safe place
for a token and no multipart file upload; processes can be started with `Proc.runCommand`.

## Decision

- **A DMS widget plugin `bagShelf`** (`clients/dms-shelf/BagShelf`): bar icon as drop target,
  a popout with a drop zone, a field for a thought or link, "Zwischenablage einstecken", the
  last 8 items with "Öffnen", "Kopieren" (text, links) and "Laden" (originals to the download
  folder), and "Aktualisieren". A Niri key binding toggles it through
  `dms ipc call widget toggle bagShelf`.
- **All Bag access through `bagc`** (ADR-0036): the token stays in the keyring or the 0600
  file, captures keep one Idempotency-Key across retries, and the widget holds no state or
  secret. bagc gains `recent` and `add --clipboard` (wl-paste: copied files, an image as PNG,
  text, a single URL as a link) for it. Arguments go to bagc as an argv array behind
  `sh -c '"$0" "$@"'`, never through shell parsing; text is passed as one `--text=` argument.
- **Honest states:** "In der Tasche." only after bagc reports stored items; partial failures
  and errors (offline, 401, 413) are shown in red with bagc's reason.
- Drag-out from the popout into other apps is not attempted (unproven on Wayland, ADR-0020).

## Consequences

- The Shelf works wherever bagc is installed and logged in; no new server code or schema.
- Each action starts a short bagc process; fine for a hand-driven shelf, not for bulk
  transfers.
- The QML is checked against the DMS plugin sources but has not run here. The owner's test
  plan (`clients/dms-shelf/README.md`) decides whether DMS stays the surface or a GTK4
  fallback is needed; its results are recorded in TODO.md and, if they change the approach,
  in a follow-up ADR.

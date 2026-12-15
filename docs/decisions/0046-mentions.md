# ADR-0046: Mentions in notes ("Erwähnt in …")

**Status:** accepted
**Date:** 2026-12-15

## Context

Vision O-01 (issue #50, wave 5, approved by the owner on 2026-12-15): while writing a thought,
typing `[[` should find an item and insert a reference; the referenced item then shows
"Erwähnt in …". Linking becomes a side effect of writing instead of a separate step. The
neutral links of ADR-0030 (`related_to`) are symmetric and made by an explicit action; a
mention has a direction (this text names that item) and lives in the text.

## Decision

- **Syntax:** `[[<item id>|label]]`, or `[[<item id>]]`. Only an item id makes a mention, so
  wiki links by name (`[[Notiz]]`, e.g. from an Obsidian import) stay plain text. The label is
  what readers see; it is not kept in sync when the item's title changes later.
- **Where:** the original text of a text item (at capture) and every item's note (at capture
  and on each edit). Up to 100 distinct mentions per item are read; the rest stays text.
- **Stored as** a directed `relation` row: `relation_type = 'mentions'`, `created_by = 'user'`,
  from the mentioning item to the mentioned one. The rows follow the text: capture and note
  edits recompute them in the same transaction, so removing `[[…]]` from the note removes the
  relation. Ids of unknown items, of other owners' items and of the item itself are ignored.
  No migration: the relation table already allows any type, and export, import and purge
  handle relations generically.
- **API:** `GET /api/v1/items/{id}/mentioned-in` lists the live items that mention a live item,
  newest mention first (offset paging, `read` scope, 404 for trashed or unknown items, as for
  links). A trashed mentioning item is hidden until it is restored.
- **Web:** typing `[[` in the capture field or in the note field opens a list below the field:
  recent items at first, search results after two letters. Arrow keys move, Enter or Tab or
  a tap inserts `[[id|headline]]`, Escape closes; the field keeps the focus and announces the
  list (`aria-autocomplete`, `aria-activedescendant`). Feed cards show mentions as their
  labels. The item view shows mentions in a text item's original as links and lists
  "Erwähnt in" above the neutral links.

## Consequences

- Mentions are separate from neutral links: "Lösen" in the link panel does not touch them,
  and a mention does not appear among the links. Removing a mention means editing the note.
- A text item's original stays immutable, so mentions in it last as long as the item.
- The search index contains the text as written, ids included. Searching for an id finds the
  mentioning items, which is harmless; labels are found as ordinary words.
- Resolving name-based wiki links from imports, and a label that follows title changes, are
  possible later without changing the stored form.

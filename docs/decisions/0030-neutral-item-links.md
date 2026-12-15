# ADR-0030: Neutral item links

**Status:** accepted
**Date:** 2026-12-15

## Context

Spec §5.5 and Phase 3C ask for manually made, neutral `related_to` links: symmetric in the UI,
reversible, with self-links and reverse-order duplicates forbidden, owner scoping kept, trash,
restore and undo defined, and the system's `duplicate_of` kept separate. The `relation` table
already exists (migration 0001) with owner-scoped foreign keys and
`UNIQUE (owner_id, source_item_id, target_item_id, relation_type)`, which is directional: A→B
and B→A were two different rows. There was no API, so existing rows can only come from
`bag import`. Drag and drop, galleries, a graph and manual type pickers stay deferred.

Options for symmetry:

1. **Two rows per link** (A→B and B→A). Every write must touch both, and a half-written pair
   is a new failure mode.
2. **One row per unordered pair, smaller id first.** A `CHECK` makes the order part of the
   schema, so the existing unique constraint already covers the reverse direction.

Options for unlinking and undo:

1. **Soft-delete a link** (`removed_at`). Keeps history, but every query and the export need a
   filter, and nothing reads that history.
2. **Delete the row; undo links again.** A link has no content of its own beyond the pair and its
   time; the items it joins are never touched.

## Decision

One row per pair and a hard delete, in migration `0010_neutral_links`:

- `CHECK (source_item_id <> target_item_id)` for every relation type, and
  `CHECK (relation_type <> 'related_to' OR source_item_id < target_item_id)`. Directional types
  (`duplicate_of`, `references`, …) keep their direction. A new index
  `relation_target_idx (owner_id, target_item_id, relation_type)` finds links from the target side.
- Before adding the constraints the migration normalizes imported rows: self-links are deleted,
  of a pair stored in both orders the earliest row (`created_at`, then `id`) stays, and the
  remaining reversed `related_to` rows are swapped. The downgrade keeps all rows and drops only
  the constraints and the index. `bag import` applies the same rules to `relations.jsonl`
  (self-links skipped, reversed pairs swapped, duplicates ignored); the export format stays 1.
- API, owner-scoped, CSRF-protected for web sessions like every edit:
  - `PUT /api/v1/items/{id}/links/{other}` links two items: `201` with the other item as a
    summary plus `linked_at` when the link is new, `200` with the existing link otherwise, from
    either side. Concurrent requests for one pair end in one row (`ON CONFLICT DO NOTHING`).
  - `DELETE /api/v1/items/{id}/links/{other}` removes it, `204`, idempotent. Neither item changes.
  - `GET /api/v1/items/{id}/links?limit=&offset=` lists live linked items, newest link first, as
    summaries with `linked_at`, paged by offset.
  - A self-link is `422`. An unknown, foreign or trashed item on either side is `404`, as for every
    other edit, so a link cannot reach another owner's item or a trashed one.
- Trash hides links: a trashed item's links are neither listed from the other side nor
  changeable, and restore brings them back unchanged. Purge deletes them with the item (it
  already removed relations in both directions). Only `related_to` rows are links; the system's
  `duplicate_of` rows are never listed or changed by this API.
- Web: the item view gets a "Verknüpft" section listing linked items (each opens the item) with
  "Lösen" and an undo notice ("Rückgängig" links again). "Verknüpfen…" opens an inline search
  panel, not a modal: search, tick several results (the item itself is never offered, existing
  links show ticked and disabled), "N verknüpfen" links them one request each, and a failed one
  stays ticked with an error. Escape or "Fertig" closes the panel and returns focus to its
  button; after linking, focus goes back to the search box. Every step works by keyboard and
  touch, with no dragging.

## Consequences

Either direction reads and writes the same row, and a half-made link cannot exist. Undo after an
unlink is a new link with a new `linked_at`, so the list order after undo is "newest first" again,
not the old position. Removed links leave no history; if one is ever needed, it is a new table.
A link count on feed rows, link suggestions and linking from the feed's "⋯" menu are not built.
The migration deletes self-links and reverse duplicates that only an import could have created;
it never deletes an item or a directional relation that is not a self-link.

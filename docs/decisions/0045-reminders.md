# ADR-0045: Wiedervorlage as `item.remind_at`

**Status:** accepted
**Date:** 2026-12-15

## Context

Vision O-04 (issue #49, wave 5, approved by the owner on 2026-12-15): "Erinnere mich in 2
Wochen / am 1. März". A Bag that only takes things in turns into a graveyard; a reminder
turns it into a tool ("Angebot vergleichen, wenn die Kündigungsfrist naht"). Due items should
come first in the feed, and optionally as a push notification.

The Merkliste (ADR-0028) already showed that an item state that every device shares fits into
one nullable item column. A separate reminder table would allow several reminders per item and
a history, but nobody asked for either, and a second table would need its own export, purge and
owner checks.

## Decision

- Migration `0013_reminders` adds `item.remind_at timestamptz NULL` and the partial index
  `item_reminder_idx (owner_id, remind_at, id) WHERE remind_at IS NOT NULL`. An item has at
  most one reminder; it is **due** once `remind_at <= now()`.
- `PUT /api/v1/items/{id}/reminder` with `{"at": "<ISO time with zone>"}` sets or replaces it;
  a time without a zone is 422, one more than ten years ahead is 422 (a mistyped year), one in
  the past is allowed and means due now. `DELETE /api/v1/items/{id}/reminder` clears it
  ("Erledigt"). Both are owner-scoped, idempotent, need the `write` scope and with a web
  session the CSRF header, and are 404 for trashed or unknown items. `updated_at` changes
  only when the time changes.
- `GET /api/v1/reminders?due=true|false&limit=&offset=` lists items with a reminder,
  soonest first (`due=true`: only due ones, `due=false`: only upcoming ones). Trashed items
  are left out and keep their reminder; restore brings it back, purge removes it.
- Summaries and item responses carry `remind_at`. The search language gets
  `ist:fällig` (`faellig`, `due`) and `ist:wiedervorlage` (`erinnerung`, `reminder`).
- Export writes `remind_at` in `items.jsonl` and import restores it; exports without it
  import without reminders, so the export format version stays 1.
- Web: a "Wiedervorlage" card in the item view with "Morgen", "In 1 Woche", "In 2 Wochen",
  "In 1 Monat", a date field and "Erledigt". The client turns each choice into 08:00 local
  time of that day (a month ahead keeps the day, or the month's last day) and sends it with
  its zone, so the server stores an exact instant. The feed, without a query or filter, shows
  a "Fällig" card above the items with "Erledigt" and "In 1 Woche" for each due item; feed
  rows show "⏰ fällig" or "⏰ am 1. März 2027".

## Not now

- **Web Push.** It needs VAPID keys, a subscription store and the browser vendors' push
  services (Mozilla, Google, Apple) as third parties that see when a notification is sent.
  The due card on the start page and `ist:fällig` cover the need without that; Web Push is
  a separate ADR when the owner wants it.
- **"Wenn ich wieder nach X suche."** A reminder bound to a search would need the search to
  record queries. Saved searches (ADR-0038) are the nearer tool.
- Several reminders per item, recurrence and snooze history: a separate table if a real need
  appears.

## Consequences

A reminder is one row update; every client (web, `bagc`, a future Shelf, scripts) gets it
through the API. The feed costs one extra small indexed query on the start page. Reminders do
not wake anything: nothing is sent, nothing runs on a schedule, a due item waits until the
owner looks. The migration adds a nullable column and an empty partial index (no table
rewrite); its downgrade drops both and every reminder.

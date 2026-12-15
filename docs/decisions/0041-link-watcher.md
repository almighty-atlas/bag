# ADR-0041: Link watcher

**Status:** accepted
**Date:** 2026-12-15

## Context

Vision P-02 (issue #46): a saved page can vanish or be rewritten, and today one only
notices when opening it. The Bag already keeps a snapshot and the extracted text from the
moment of saving (`url_fetch`, ADR-0015); what is missing is noticing that the live page
went away or changed, and pointing to the saved version.

Fetching saved links again sends requests to third-party hosts on the owner's behalf, so
how often, how many and what is sent needs a recorded decision.

## Decision

- **When:** the worker's daily maintenance (`BAG_MAINTENANCE_INTERVAL_HOURS`) checks the
  links whose last check, or else their fetch at capture, is older than
  `BAG_LINK_CHECK_DAYS` (default 30), oldest first, at most `BAG_LINK_CHECK_BATCH`
  (default 40) per run. `bag check-links [--limit N]` runs the same check by hand. Items in
  the trash are not checked. `BAG_LINK_CHECK_DAYS=0` turns the watcher off, and so does
  `BAG_FETCH_URLS=false`.
- **Politeness:** at most one request per host and run, with
  `BAG_LINK_CHECK_DELAY_SECONDS` (default 2) between requests. The request is the same GET
  as `url_fetch`, with the same User-Agent, SSRF policy, redirect, size and time limits; a
  destination that is now private is skipped. A plain GET rather than HEAD, because many
  servers answer HEAD wrongly, and because the text is needed to notice a change.
- **Verdict** in `item.metadata.link_check` (`status`, `checked_at`, `since`,
  `http_status`, `similarity`, `final_url`, `failures`):
  - `gone`: HTTP 404 or 410, at once.
  - `unreachable`: three failed checks in a row (timeouts, refused connections, 5xx, and
    also 401/403/429, which are often bot walls rather than proof that a page is gone);
    `failing` until then.
  - `changed`: the page's words overlap the saved text's words by less than half
    (Jaccard). Only HTML and plain text are compared; other types answer `ok`.
  - `ok` otherwise; `since` records when the current status was first seen.
- **Nothing is replaced:** the snapshot, extracted text, title and `updated_at` stay as
  they are; the check never creates a new version (that is P-03). Only the small status is
  written.
- **Shown:** feed and search rows carry `link_status` (`gone`, `unreachable`, `changed`,
  else null) and show "Seite offline" or "Seite verändert"; the item detail carries
  `link_check` and explains the status with a button "Archivierte Fassung anzeigen" for
  the sandboxed snapshot (ADR-0005 rules unchanged). The query words `ist:offline`
  (`kaputt`, `weg`, `broken`, `gone`) and `ist:verändert` (`changed`) find them.

## Consequences

- A Bag with many links checks each about every 30 days only if the batch keeps up
  (40 a day is 1,200 a month); larger collections take longer, which is accepted.
- Pages behind logins, cookie walls or bot protection may show as `unreachable` or
  `changed` without having changed for a human; the notice says what was seen and keeps
  the saved version, so a wrong verdict costs nothing.
- Dynamic pages (news front pages, shops) will often count as `changed`; the threshold is
  deliberately low to reduce that noise.
- The checks are visible to the linked sites as occasional requests from the server.

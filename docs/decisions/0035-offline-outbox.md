# ADR-0035: Offline outbox for captures from the web form

**Status:** accepted
**Date:** 2026-12-15

## Context

Shared content (Web Share Target) already waits in Cache Storage until the server confirms
it (`share-store.ts`): one batch per share, the meta entry written last, a `.saved` marker
per confirmed file, and nothing discarded without asking. Text typed into the capture form
and files picked there had no such safety net. Without a connection the form showed
"Speichern nicht bestätigt" and kept the input only for as long as the tab stayed open.
Vision V-03 (issue #38) asks that no capture is lost without a connection either: it
waits, is sent as soon as possible, shows a counter, and is discarded only on request.

## Decision

The capture form writes every save into the same store as a share before it sends
anything: one batch with the exact form content and note (`form` in the batch meta) and
the picked files. The batch is then sent through `saveBatch`, the same path shares use, so
capture IDs derive from the batch (`derivedKey`). A resend after a reload, in another tab
or after a restart replays the same key and cannot create a duplicate.

- **Confirmed:** the batch is removed, as for shares.
- **Outcome unknown** (no response, 408, 5xx): the batch stays in the outbox and the form
  is cleared with the notice "Keine Verbindung – wartet im Ausgangskorb". The feed shows
  "n warten auf Verbindung".
- **Refused** (any other 4xx): no retry would succeed unchanged. The batch records the
  server's reason and is no longer sent automatically. It stays listed with that reason
  until the user discards it. A 401 is not a refusal: the entry waits for the next login,
  and the form says so ("Die Anmeldung ist abgelaufen …").
- **Resend:** whenever the app opens, on the browser's `online` event, every 30 seconds
  while entries wait, and on "Jetzt senden". After a send that left entries waiting, three
  quick retries follow (2, 5 and 10 seconds; added 2026-12-15), so a connection that is
  back just after the app opened, with no `online` event to come, does not leave a capture
  waiting half a minute. Batches are sent one after another, each
  under the existing per-batch lock, so two tabs never send one batch twice at the same
  time.
- **Discard** asks first, as for shares.
- **No Cache Storage** (plain HTTP outside localhost, private modes that refuse it): the
  form sends directly as before, with the old in-memory retry.
- **Storing fails** (quota): the same direct fallback applies, and the user is told that
  this capture is not protected offline.

Shares keep their own flow: a shared batch is still opened in the form, can be edited and
is saved by an explicit "In die Tasche"; only form batches are sent automatically.

The service worker is unchanged. Background Sync, which could send while no tab is open,
exists only in Chromium-based browsers and not in Safari. Entries therefore wait for the
next time the app is opened. That is a gap to close later, not part of this decision.

## Consequences

- Text and files from the form survive closing the tab, a reload and a browser restart
  until the server confirms them, within the browser's storage quota for the origin.
- Each form save writes to Cache Storage first; for large files this doubles local I/O
  once. A successful save removes the copy right away.
- The outbox lives per browser profile. A cleared site storage or an uninstalled PWA loses
  waiting entries, as it loses pending shares. The counter makes that state visible.

## Verification

Unit tests in `src/outbox.test.tsx` cover writing and sending, unknown outcome versus
refusal, the replayed key and discarding. The Playwright test `e2e/offline.e2e.ts` turns
the browser offline, saves text and a file, checks the counter, goes online and finds both
items in the feed exactly once.

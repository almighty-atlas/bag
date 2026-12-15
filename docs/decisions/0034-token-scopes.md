# ADR-0034: Token scopes and expiry, enforced centrally

**Status:** accepted
**Date:** 2026-12-15

## Context

Every bearer token could read, change and delete everything its owner has. The clients
planned in vision wave 2 (iOS Shortcut C-08, browser extension C-01, `bagc` C-03) live on
devices that are lost, shared or compromised more often than the server; most of them
only ever save. Vision S-02 (issue #34) asks for least privilege before they ship.

## Decision

`api_token` gains `scopes text[]` and `expires_at timestamptz` (migration
`0011_token_scopes`). Three scopes exist, checked by a constraint:

| Scope | Allows |
| --- | --- |
| `capture` | `POST /api/v1/capture/*` (text, URL, file; the web share target uses these too) |
| `read` | every other `GET`/`HEAD`/`OPTIONS` request: feed, search, items, originals |
| `write` | every other unsafe request: edit, tags and collections, links, pins, trash, restore, reprocess |

The check lives in one place, the `identity()` dependency, which derives the needed scope
from method and path (`bag.api.required_scope`). No route can forget it, and a new route
is `read` or `write` by default, never open. `GET /api/v1/session` needs no scope so any
client can show what its token may do (`scopes` in the response). A token without the
needed scope gets 403 with the missing scope named. Token administration stays
session-only (ADR-0016), whatever a token's scopes. Web sessions always have every scope.

Existing tokens keep every scope (column default), so upgrades break no client. New tokens
from `bag token create` and `POST /api/v1/tokens` also default to every scope, for
compatibility; the web form preselects "Nur einstecken" and offers "Einstecken und lesen"
and "Voller Zugriff" as presets rather than free combinations. `bag token create --scope
capture` (repeatable) and `--expires-days N` set them on the server.

`expires_at` is optional; authentication treats an expired token exactly like a revoked
one. Expiry must lie in the future and carry a time zone. Expired rows stay listed.

## Consequences

- A stolen capture token can fill the inbox but cannot read, change or delete anything.
  It can still learn whether a text it already knows exists, because the capture response
  names `duplicate_of`; this reveals an ID, not content, and is accepted.
- Clients with only `capture` cannot link a saved quote to its page or fetch a preview;
  the browser extension links quote and page only when its token also has `write`.
- Scopes are coarse on purpose. Per-collection or per-route grants would need a policy
  language and are not planned.
- Recovery (`bag token recover`) issues a token with every scope, since it replaces lost
  full access.

## Verification

`tests/test_token_scopes.py` walks every API route registered in the application and
asserts that a token lacking the derived scope gets 403, so a new route cannot slip past.
It also covers capture-only use, expiry, unchanged old tokens, web and CLI creation.

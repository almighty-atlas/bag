# ADR-0047: The Bag as an MCP server (`bagc mcp`)

**Status:** accepted
**Date:** 2026-12-15

## Context

Vision A-04 (issue #51, wave 5, approved by the owner on 2026-12-15): AI assistants (Claude
and others) should be able to read the Bag, so it becomes the long-term memory of every tool
without becoming a chatbot itself. The intelligence stays outside, the data stays inside, and
access can be revoked. The Model Context Protocol (MCP) is how assistants such as Claude
Desktop and Claude Code call outside tools. Token scopes (S-02, ADR-0034) already separate
reading from saving and editing.

Two shapes were possible: an MCP endpoint inside the API (streamable HTTP), or a local stdio
server that the assistant starts and that speaks the public API. The first needs a new
authenticated, long-lived HTTP surface on the server; the second adds nothing to the server.

## Decision

- **`bagc mcp`**, a subcommand of the existing command-line client (ADR-0036): a stdio MCP
  server, standard library only, one JSON-RPC 2.0 message per line. It uses the URL and token
  that `bagc login` stored (or `BAG_URL`/`BAG_TOKEN`), and only the public API, so every rule
  the API enforces (owner scope, token scopes, expiry, revocation, rate limits) applies.
- **Tools, read-only:** `search_bag` (the search language of ADR-0038), `get_item` (fields,
  note and at most 20,000 characters of text), `list_links` (neutral links and "Erwähnt in",
  ADR-0030/0046) and `recent_items`. All carry `readOnlyHint`.
- **Saving is opt-in twice:** `save_to_bag` (a text or a link with a note, source `mcp`) is
  only offered when the server runs with `--allow-capture`, and the token must have the
  `capture` scope. Editing, deleting, linking and downloading originals are not offered.
- **Recommended token:** one per assistant, scope `read` (plus `capture` if saving is
  wanted), with an expiry. Its "last used" time shows on the Token page; revoking it cuts the
  assistant off at once.
- **Untrusted content:** saved pages, mails and notes can contain text that reads like
  instructions. The server's `instructions` and every tool description tell the assistant to
  treat returned content as data, not instructions. The read-only tool set limits what a
  manipulated assistant can do through this server.
- Protocol versions 2024-11-05 to 2025-11-25 are accepted; the client's version is echoed when
  known. Errors of the Bag (401, 403, 404, offline) are tool results with `isError`, so the
  assistant can explain them; malformed messages are JSON-RPC errors.

## Not now

- **Audit log (V-05).** Each request is already logged by the API without content, and the
  token's last use is recorded; a per-access event log is V-05's own ADR.
- **A remote MCP endpoint** in the API for assistants that cannot start a local process (web
  and phone apps). It needs its own authentication design (OAuth for MCP) and a separate ADR.
- Resources and prompts: tools are enough for search and reading.

## Consequences

Any machine with `bagc` and a token can give a local assistant read access to the Bag; nothing
changes on the server. What an assistant reads leaves the Bag towards that assistant's
provider, which is the point of the feature and the reason for a separate, revocable,
read-only token.

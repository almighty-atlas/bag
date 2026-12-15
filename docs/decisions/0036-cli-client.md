# ADR-0036: `bagc`, a separate command-line client on the public API

**Status:** accepted
**Date:** 2026-12-15

## Context

`bag` is the server administration tool: it talks to the database directly. People and
shell scripts need a client for the public API instead (vision C-03, issue #37). The open
questions were its name, where its token lives, and whether it ships on its own.

## Decision

- **Name and package:** `bagc` in its own package `bag-client` under `clients/cli/`, so
  it never collides with the server's `bag` and installs without the server's dependencies
  (`pipx install ./clients/cli`). It uses only the Python 3.11+ standard library
  (`urllib`, `json`, `mimetypes`, `tomllib`), so nothing new enters the supply chain.
- **Only the public API**, with a bearer token: no database access, no admin functions,
  so every limit of the token's scopes (ADR-0034) applies.
- **Configuration:** the URL in `~/.config/bag/client.toml` (honouring
  `XDG_CONFIG_HOME`). The token comes from `BAG_TOKEN`, then the libsecret keyring through
  `secret-tool`, then `~/.config/bag/token`. That file is created 0600 and refused when
  group or others may read it. Neither file is ever printed. The macOS Keychain is not used
  because the `security` tool accepts a password only as an argument, visible to other
  processes. macOS uses the file.
- **Captures** send `source: "cli"` and an `Idempotency-Key`, and retry up to three times
  with that key on network errors, 408 and 5xx.
- **Releases:** no separate release track yet. The package is built in CI (`uv build
  clients/cli`) and installed from the checkout; publishing it needs an explicit request
  (AGENTS.md).

## Consequences

- Two Python packages live in one repository. The client's tests run in the main pytest
  suite (`pythonpath` includes `clients/cli/src`), and mypy checks it as well.
- `bagc` reads a whole file into memory before uploading it; uploads are limited by the
  server's `BAG_MAX_UPLOAD_BYTES` anyway.

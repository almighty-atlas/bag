# bagc – Bag of Holding from the terminal

`bagc` saves text, links and files into a Bag of Holding server and gets them back. It
speaks only the public HTTP API, needs nothing but Python 3.11+ (standard library only)
and is separate from the server's admin tool `bag` (ADR-0036).

## Install

```sh
pipx install ./clients/cli          # from a checkout of this repository
bagc --version
```

## Sign in

Create a token first: in the web app on the **Token** page, or on the server with
`bag token create --name laptop-cli --scope capture --scope read`. Choose the scopes the
client needs: `capture` to save, `read` for `find` and `get` (ADR-0034).

```sh
bagc login --url https://bag.example.org   # asks for the token, checks it, stores it
bagc whoami                                # account, scopes, expiry
```

The URL goes to `~/.config/bag/client.toml`. The token goes to the desktop keyring through
`secret-tool` (libsecret: GNOME Keyring, KeePassXC) when that is installed, otherwise to
`~/.config/bag/token` with mode 0600; `bagc` refuses that file if others can read it.
`bagc login --file` forces the file. For scripts, `BAG_TOKEN` (and optionally `BAG_URL`)
in the environment take precedence. `bagc logout` forgets the stored token.

## Use

```sh
echo "Idee unterm Duschen" | bagc add            # text from standard input
bagc add -t "Rückruf Steuerbüro" --note dringend  # text as argument, with a note
bagc add https://example.org/artikel rechnung.pdf # links and files, several at once
bagc add scan.pdf --captured-at 2025-03-01T10:00:00+01:00
bagc find steuer 2025                            # id, kind, title per line
bagc find steuer --kind pdf --json               # full results as JSON
bagc get ID -o rechnung.pdf                      # the original file
bagc get ID -O                                   # … under its original name
bagc get ID                                      # text of a note, URL of a link
bagc open ID                                     # the item in the web app
```

Every saved item has the source `cli`. `--json` on `add` and `find` prints
machine-readable output.

**Retries.** Each `add` sends an `Idempotency-Key` and retries up to three times (after 1,
2 and 4 seconds) on network errors, 408 and 5xx, always with the same key. The server
therefore stores each item at most once, even when an answer was lost. Refusals (4xx) are
not retried.

**Exit codes.** 0 success; 1 the server refused (some `add` inputs may have been saved; see
the output); 2 usage or configuration error; 3 server not reachable after the retries.

**Example: file every invoice from the download folder.**

```sh
for f in ~/Downloads/Rechnung*.pdf; do bagc add "$f" --note Rechnung && mv "$f" ~/Archiv/; done
```

## Clipboard and recent items

`bagc add --clipboard` saves what the Wayland clipboard holds (needs `wl-paste` from
wl-clipboard): copied files as files, an image as `Zwischenablage-<time>.png`, text as text,
a single http(s) address as a link. `bagc recent [--limit N] [--json]` lists the last saved
items. Both are what the DMS Bag Shelf (`clients/dms-shelf`) calls.

## For AI assistants: `bagc mcp`

`bagc mcp` makes the Bag available to an AI assistant that speaks the Model Context Protocol
(Claude Desktop, Claude Code and others; [ADR-0047](../../docs/decisions/0047-mcp-server.md)).
The assistant starts it and can then search the Bag, read items and follow their links.
Nothing is changed. Use a token of its own, scope "Nur lesen" (read), with an expiry, so you
can revoke it at any time:

```sh
BAG_TOKEN=<read-only token> bagc mcp      # try it: it waits for JSON-RPC on stdin
```

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "bag": {
      "command": "bagc",
      "args": ["mcp"],
      "env": { "BAG_URL": "https://bag.example.org", "BAG_TOKEN": "<read-only token>" }
    }
  }
}
```

Claude Code: `claude mcp add bag -e BAG_URL=https://bag.example.org -e BAG_TOKEN=<token> -- bagc mcp`.
Without `BAG_URL`/`BAG_TOKEN` it uses what `bagc login` stored.

Tools: `search_bag` (with the search language: `art:pdf`, `tag:x`, `site:host`, `jahr:2025`),
`get_item` (up to 20,000 characters of text), `list_links` (links and "Erwähnt in") and
`recent_items`. With `bagc mcp --allow-capture` and a token that also has the capture scope,
`save_to_bag` saves a text or a link (source `mcp`). What the assistant reads goes to its
provider; saved pages and mails may contain text meant to steer it, which the server marks
as data, not instructions.

## Tests

`tests/test_bagc.py` runs every command against the real app (through a small transport
adapter) including lost answers and retries; `scripts/e2e.sh` runs `bagc` against the full
stack.

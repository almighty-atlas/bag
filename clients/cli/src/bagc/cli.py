"""bagc: put things into Bag of Holding and get them back, from the terminal.

bagc login --url https://bag.example.org      # asks for a token, checks and stores it
echo "Idee" | bagc add                        # text from stdin
bagc add rechnung.pdf https://example.org/a   # files and links
bagc find steuer 2025
bagc get ID -o datei.pdf
bagc open ID
bagc add --clipboard                          # what the Wayland clipboard holds
bagc recent                                   # the last saved items
bagc mcp                                      # the Bag for an AI assistant (MCP, read-only)
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
import webbrowser
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import unquote, urlencode
from uuid import UUID

from bagc import __version__, clipboard, config
from bagc.http import ApiError, Client, NetworkError, Transport
from bagc.mcp import Server, serve

EXIT_OK, EXIT_API, EXIT_USAGE, EXIT_NETWORK = 0, 1, 2, 3
URL = re.compile(r"^https?://\S+$", re.IGNORECASE)
Pasted = tuple[list[tuple[str, str | Path]], list[Path]]


class UsageError(Exception):
    pass


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="bagc", description="Client for a Bag of Holding server (public API only)."
    )
    root.add_argument("--version", action="version", version=f"bagc {__version__}")
    commands = root.add_subparsers(dest="command", required=True)

    login = commands.add_parser("login", help="store the server URL and a token")
    login.add_argument("--url", help="server URL, e.g. https://bag.example.org")
    login.add_argument(
        "--file",
        action="store_true",
        help="store the token in ~/.config/bag/token (0600) even if a keyring exists",
    )
    commands.add_parser("logout", help="forget the stored token")
    commands.add_parser("whoami", help="show the account and what the token may do")

    add = commands.add_parser("add", help="save text, links and files")
    add.add_argument("targets", nargs="*", help="file, http(s) URL, or - for text from stdin")
    add.add_argument("-t", "--text", action="append", default=[], help="save this text")
    add.add_argument(
        "-c", "--clipboard", action="store_true", help="save what the clipboard holds (wl-paste)"
    )
    add.add_argument("-n", "--note", help="a thought to keep with it")
    add.add_argument("--captured-at", help="original time, ISO 8601 with time zone")
    add.add_argument("--json", action="store_true", help="machine-readable output")

    find = commands.add_parser("find", help="search")
    find.add_argument("query", nargs="+")
    find.add_argument("--kind", help="only this kind, e.g. text, url, file, image, pdf")
    find.add_argument("--limit", type=int, default=20, choices=range(1, 101), metavar="1-100")
    find.add_argument("--json", action="store_true", help="machine-readable output")

    recent = commands.add_parser("recent", help="the most recently saved items")
    recent.add_argument("--limit", type=int, default=10, choices=range(1, 101), metavar="1-100")
    recent.add_argument("--json", action="store_true", help="machine-readable output")

    get = commands.add_parser("get", help="write an item's original (or its text) out")
    get.add_argument("id")
    target = get.add_mutually_exclusive_group()
    target.add_argument("-o", "--output", help="file to write; - for stdout")
    target.add_argument(
        "-O", "--remote-name", action="store_true", help="save under the original file name"
    )

    open_ = commands.add_parser("open", help="open the item in the web app")
    open_.add_argument("id")

    mcp = commands.add_parser(
        "mcp", help="serve the Bag to an AI assistant (Model Context Protocol over stdio)"
    )
    mcp.add_argument(
        "--allow-capture",
        action="store_true",
        help="also offer save_to_bag (the token needs the capture scope)",
    )
    return root


def item_id(value: str) -> str:
    try:
        return str(UUID(value))
    except ValueError:
        raise UsageError(f"Not an item ID: {value!r}") from None


def captured_at(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise UsageError(f"--captured-at is not ISO 8601: {value!r}") from None
    if moment.tzinfo is None:
        raise UsageError("--captured-at needs a time zone, e.g. 2025-03-01T10:00:00+01:00")
    return moment.isoformat()


def plan(
    args: argparse.Namespace, stdin: TextIO, pasted: list[tuple[str, str | Path]] | None = None
) -> list[tuple[str, str | Path]]:
    """What `add` will save, checked before anything is sent."""
    items: list[tuple[str, str | Path]] = [("text", text) for text in args.text]
    items += pasted or []
    targets = list(args.targets)
    if not targets and not items:
        if stdin.isatty():
            raise UsageError("Nothing to add: name a file or URL, use --text, or pipe text in")
        targets = ["-"]
    for target in targets:
        if target == "-":
            content = stdin.read()
            if not content.strip():
                raise UsageError("Standard input is empty")
            items.append(("text", content))
        elif URL.match(target) and not Path(target).exists():
            items.append(("url", target))
        else:
            path = Path(target)
            if not path.is_file():
                raise UsageError(f"No such file: {target}")
            items.append(("file", path))
    return items


def label(kind: str, value: str | Path) -> str:
    if isinstance(value, Path):
        return value.name
    first = value.strip().splitlines()[0] if value.strip() else ""
    return first if len(first) <= 60 else first[:59] + "…"


def connect(transport: Transport | None) -> Client:
    url = config.read_url()
    return Client(url, config.read_token(url).value, transport)


def run(
    argv: Sequence[str] | None,
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    transport: Transport | None = None,
    open_browser: Callable[[str], object] = webbrowser.open,
    ask_token: Callable[[str], str] = getpass.getpass,
    paste: Callable[[], Pasted] = clipboard.read,
) -> int:
    """Runs one command; errors become a message on stderr and an exit code."""
    args = parser().parse_args(argv)
    try:
        return command(args, stdin, stdout, stderr, transport, open_browser, ask_token, paste)
    except (UsageError, config.ConfigError) as exc:
        stderr.write(f"bagc: {exc}\n")
        return EXIT_USAGE
    except ApiError as exc:
        hint = ""
        if exc.status == 401:
            hint = " (token wrong, revoked or expired: run `bagc login`)"
        elif exc.status == 403:
            hint = " (this token lacks the scope; create one with more scopes)"
        stderr.write(f"bagc: {exc}{hint}\n")
        return EXIT_API
    except NetworkError as exc:
        stderr.write(f"bagc: server not reachable: {exc}\n")
        return EXIT_NETWORK


def command(
    args: argparse.Namespace,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    transport: Transport | None,
    open_browser: Callable[[str], object],
    ask_token: Callable[[str], str],
    paste: Callable[[], Pasted] = clipboard.read,
) -> int:
    out = stdout.write

    if args.command == "login":
        url = config.normalize_url(args.url) if args.url else config.read_url()
        token = stdin.read().strip() if not stdin.isatty() else ask_token("Token: ").strip()
        if not token:
            raise UsageError("No token given")
        who = Client(url, token, transport).session()
        config.write_url(url)
        where = config.store_token(url, token, prefer_keyring=not args.file)
        out(f"Signed in to {url} as {who.get('display_name')}; token stored in {where}.\n")
        out(f"This token may: {', '.join(who.get('scopes', []))}.\n")
        return EXIT_OK

    if args.command == "logout":
        removed = config.forget_token(config.read_url())
        out(f"Removed: {', '.join(removed)}\n" if removed else "No stored token.\n")
        return EXIT_OK

    if args.command == "open":
        url = f"{config.read_url()}/#/items/{item_id(args.id)}"
        open_browser(url)
        out(url + "\n")
        return EXIT_OK

    if args.command == "add":
        temporary: list[Path] = []
        try:
            pasted: list[tuple[str, str | Path]] = []
            if args.clipboard:
                try:
                    pasted, temporary = paste()
                except clipboard.ClipboardError as exc:
                    raise UsageError(str(exc)) from None
            return add(args, plan(args, stdin, pasted), stdout, stderr, transport)
        finally:
            for path in temporary:
                path.unlink(missing_ok=True)
                try:
                    path.parent.rmdir()
                except OSError:
                    pass

    client = connect(transport)

    if args.command == "whoami":
        who = client.session()
        out(f"{who.get('display_name')} on {client.base_url} via {who.get('via')}\n")
        out(f"Scopes: {', '.join(who.get('scopes', []))}\n")
        if who.get("expires_at"):
            out(f"Expires: {who['expires_at']}\n")
        return EXIT_OK

    if args.command == "find":
        found = client.search(" ".join(args.query), kind=args.kind, limit=args.limit)
        if args.json:
            out(json.dumps(found, ensure_ascii=False, indent=2) + "\n")
            return EXIT_OK
        for row in found:
            title = row.get("title") or row.get("original_filename") or row.get("source_url")
            text = title or (row.get("snippet") or row.get("excerpt") or "").replace("\n", " ")
            out(f"{row['id']}  {row['kind']:<6}  {text[:80]}\n")
        if not found:
            stderr.write("Nothing found.\n")
        return EXIT_OK

    if args.command == "get":
        identifier = item_id(args.id)
        original = client.original(identifier)
        if original is not None:
            data = original.body
            name = remote_name(original.headers.get("content-disposition", "")) or identifier
        else:
            item = client.item(identifier)
            text = (
                item.get("content") if item.get("content") is not None else item.get("source_url")
            )
            data = (text or "").encode("utf-8")
            if text and not text.endswith("\n"):
                data += b"\n"
            name = f"{identifier}.txt"
        target = name if args.remote_name else args.output
        if target in (None, "-"):
            if target is None and stdout.isatty() and original is not None and b"\0" in data:
                raise UsageError("Binary original: use -o FILE or -O")
            stdout.flush()
            binary = getattr(stdout, "buffer", None)
            if binary is not None:
                binary.write(data)
                binary.flush()
            else:
                out(data.decode("utf-8", "replace"))
            return EXIT_OK
        path = Path(target)
        if args.remote_name and path.exists():
            raise UsageError(f"{path} exists; use -o to choose another name")
        path.write_bytes(data)
        stderr.write(f"Wrote {path} ({len(data)} bytes)\n")
        return EXIT_OK

    if args.command == "mcp":
        client = connect(transport)
        stderr.write(f"bagc mcp: serving {client.base_url} on stdin/stdout\n")
        serve(
            Server(client, allow_capture=args.allow_capture, web_url=client.base_url), stdin, stdout
        )
        return EXIT_OK

    if args.command == "recent":
        params = urlencode({"limit": str(args.limit)})
        rows = client.get_json(f"/api/v1/items?{params}")["items"]
        if args.json:
            out(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
            return EXIT_OK
        for row in rows:
            title = row.get("title") or row.get("original_filename") or row.get("source_url")
            text = title or (row.get("excerpt") or row.get("user_note") or "").replace("\n", " ")
            out(f"{row['id']}  {row['kind']:<6}  {text[:80]}\n")
        return EXIT_OK

    raise AssertionError(args.command)


def add(
    args: argparse.Namespace,
    items: list[tuple[str, str | Path]],
    stdout: TextIO,
    stderr: TextIO,
    transport: Transport | None,
) -> int:
    out = stdout.write
    moment = captured_at(args.captured_at)
    client = connect(transport)
    results: list[dict[str, Any]] = []
    failed = False
    for kind, value in items:
        try:
            saved = client.capture(kind, value, note=args.note, captured_at=moment)
        except ApiError as exc:
            failed = True
            results.append({"input": label(kind, value), "error": exc.detail, "status": exc.status})
            if not args.json:
                stderr.write(f"Not saved: {label(kind, value)}: {exc.detail}\n")
            continue
        results.append({"input": label(kind, value), **saved})
        if not args.json:
            duplicate = saved.get("duplicate_of")
            suffix = f" (already there as {duplicate})" if duplicate else ""
            out(f"Saved {kind} {label(kind, value)}: {saved['id']}{suffix}\n")
    if args.json:
        out(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
    return EXIT_API if failed else EXIT_OK


def remote_name(disposition: str) -> str | None:
    """The file name from Content-Disposition, reduced to a plain name in this directory."""
    match = re.search(r"filename\*=UTF-8''([^;]+)", disposition)
    if not match:
        return None
    name = os.path.basename(unquote(match.group(1)).replace("\\", "/")).strip()
    return name if name not in {"", ".", ".."} else None


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return run(argv, stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr)
    except KeyboardInterrupt:
        return 130

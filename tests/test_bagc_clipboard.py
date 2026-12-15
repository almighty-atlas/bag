"""bagc add --clipboard and bagc recent (used by the DMS Shelf, ADR-0048)."""

import io
import json
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import pytest
from bag.config import Settings
from bag.db import connection
from bagc import clipboard
from bagc.cli import run
from fastapi.testclient import TestClient
from helpers import PNG
from test_bagc import Tty, Wire, bagc, home, login

__all__ = ["home"]


def fake(contents: dict[str, bytes]) -> clipboard.Run:
    """wl-paste answering from a dict: type -> bytes."""

    def run(args: Sequence[str]) -> bytes:
        if list(args) == ["--list-types"]:
            return "\n".join(contents).encode()
        kind = args[list(args).index("--type") + 1]
        return contents[kind]

    return run


NOW = lambda: datetime(2026, 12, 15, 18, 30, 5)  # noqa: E731


def test_clipboard_kinds(tmp_path: Path) -> None:
    doc = tmp_path / "Rechnung März.pdf"
    doc.write_bytes(b"%PDF-1.4")
    uri = f"file://{str(doc).replace(' ', '%20').replace('ä', '%C3%A4')}\n# comment\n"
    items, temp = clipboard.read(fake({"text/uri-list": uri.encode(), "text/plain": b"x"}), NOW)
    assert items == [("file", doc)] and temp == []

    items, temp = clipboard.read(fake({"image/png": PNG, "text/html": b"<img>"}), NOW)
    assert items[0][0] == "file" and temp == [items[0][1]]
    assert temp[0].name == "Zwischenablage-20261215-183005.png"
    assert temp[0].read_bytes() == PNG

    link = fake({"text/plain;charset=utf-8": b" https://example.org/a?b=1 \n"})
    assert clipboard.read(link, NOW) == ([("url", "https://example.org/a?b=1")], [])
    words = fake({"UTF8_STRING": "Idee für später\nzweite Zeile".encode()})
    assert clipboard.read(words, NOW) == ([("text", "Idee für später\nzweite Zeile")], [])

    with pytest.raises(clipboard.ClipboardError, match="Not a file"):
        clipboard.read(fake({"text/uri-list": b"file:///gibt/es/nicht"}), NOW)
    with pytest.raises(clipboard.ClipboardError, match="Nothing in the clipboard"):
        clipboard.read(fake({"application/x-thing": b"?"}), NOW)
    with pytest.raises(clipboard.ClipboardError, match="empty"):
        clipboard.read(fake({"text/plain": b"   "}), NOW)


@pytest.mark.integration
def test_add_clipboard_and_recent(
    settings: Settings, client: TestClient, token: str, home: Path
) -> None:
    wire = Wire(client)
    login(wire, token)
    temp: list[Path] = []

    def paste() -> tuple[list[tuple[str, str | Path]], list[Path]]:
        items, made = clipboard.read(fake({"image/png": PNG}), NOW)
        temp.extend(made)
        return items, made

    out, err = io.StringIO(), io.StringIO()
    code = run(
        ["add", "--clipboard", "--note", "Screenshot", "--json"],
        stdin=Tty(),
        stdout=out,
        stderr=err,
        transport=wire,
        paste=paste,
    )
    assert code == 0, err.getvalue()
    saved = json.loads(out.getvalue())
    assert saved[0]["input"] == "Zwischenablage-20261215-183005.png"
    # The temporary file and its folder are gone after the upload.
    assert temp and not temp[0].exists() and not temp[0].parent.exists()
    with connection(settings) as conn:
        row = conn.execute("SELECT kind, original_filename, user_note FROM item").fetchone()
    assert row == {
        "kind": "image",
        "original_filename": "Zwischenablage-20261215-183005.png",
        "user_note": "Screenshot",
    }

    def empty() -> tuple[list[tuple[str, str | Path]], list[Path]]:
        raise clipboard.ClipboardError("The clipboard is empty")

    err = io.StringIO()
    code = run(
        ["add", "-c"], stdin=Tty(), stdout=io.StringIO(), stderr=err, transport=wire, paste=empty
    )
    assert code == 2 and "clipboard is empty" in err.getvalue()

    assert bagc(wire, "add", "-t", "Zweiter Eintrag")[0] == 0
    code, out_text, _, _ = bagc(wire, "recent", "--limit", "1")
    assert code == 0 and "Zweiter Eintrag" in out_text and out_text.count("\n") == 1
    code, out_text, _, _ = bagc(wire, "recent", "--json")
    rows = json.loads(out_text)
    assert [row["kind"] for row in rows] == ["text", "image"]

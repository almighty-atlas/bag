"""The Wayland clipboard for `bagc add --clipboard`, read with wl-paste (wl-clipboard).

Copied files (text/uri-list) become files, an image becomes a PNG file, text becomes text or,
when it is one http(s) address, a link. Nothing is read unless the user asks for it.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

Run = Callable[[Sequence[str]], bytes]
URL = re.compile(r"^https?://\S+$", re.IGNORECASE)
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")
TEXT_TYPES = ("text/plain;charset=utf-8", "UTF8_STRING", "text/plain", "STRING", "TEXT")
SUFFIX = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}
MAX_BYTES = 200 * 1024 * 1024


class ClipboardError(Exception):
    pass


def wl_paste(args: Sequence[str]) -> bytes:
    try:
        done = subprocess.run(["wl-paste", *args], capture_output=True, timeout=10, check=False)
    except FileNotFoundError:
        raise ClipboardError("wl-paste not found: install wl-clipboard") from None
    except subprocess.TimeoutExpired:
        raise ClipboardError("The clipboard did not answer") from None
    if done.returncode != 0:
        raise ClipboardError("The clipboard is empty")
    if len(done.stdout) > MAX_BYTES:
        raise ClipboardError("The clipboard content is too large")
    return done.stdout


def _files(uri_list: str) -> list[tuple[str, str | Path]]:
    items: list[tuple[str, str | Path]] = []
    for line in uri_list.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parsed = urlparse(line)
        if parsed.scheme == "file" and parsed.netloc in ("", "localhost"):
            path = Path(unquote(parsed.path))
            if not path.is_file():
                raise ClipboardError(f"Not a file: {path}")
            items.append(("file", path))
        elif URL.match(line):
            items.append(("url", line))
    return items


def read(
    run: Run = wl_paste, now: Callable[[], datetime] = datetime.now
) -> tuple[list[tuple[str, str | Path]], list[Path]]:
    """What the clipboard holds as `add` items, and temporary files to remove afterwards."""
    types = run(["--list-types"]).decode("utf-8", "replace").split()
    if "text/uri-list" in types:
        items = _files(run(["--no-newline", "--type", "text/uri-list"]).decode("utf-8", "replace"))
        if items:
            return items, []
    image = next((kind for kind in IMAGE_TYPES if kind in types), None)
    if image is not None:
        data = run(["--type", image])
        folder = Path(tempfile.mkdtemp(prefix="bagc-"))
        path = folder / f"Zwischenablage-{now():%Y%m%d-%H%M%S}{SUFFIX[image]}"
        path.write_bytes(data)
        return [("file", path)], [path]
    text_type = next((kind for kind in TEXT_TYPES if kind in types), None)
    if text_type is None:
        raise ClipboardError("Nothing in the clipboard that the Bag can take")
    text = run(["--no-newline", "--type", text_type]).decode("utf-8", "replace")
    if not text.strip():
        raise ClipboardError("The clipboard is empty")
    stripped = text.strip()
    return ([("url", stripped)] if URL.match(stripped) else [("text", text)]), []

"""One-time imports from the old world (vision C-09, ADR-0042).

Each format is read by a small parser into `Entry` values; every entry is then captured
like any other capture, with its original date as `captured_at`, `import:<format>` as
source and a client capture ID derived from format and source key, so a second run of the
same import creates nothing twice. Files referenced by an export (Keep, Telegram) must lie
inside the export directory; nothing is ever fetched to read an export.
"""

import base64
import csv
import hashlib
import html
import io
import json
import logging
import os
import re
import xml.etree.ElementTree as ET  # noqa: S405 - entities are refused before parsing
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Final, Literal
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import ValidationError

from bag.capture import capture_file, capture_text, capture_url, update_item
from bag.config import Settings
from bag.db import connection
from bag.fetch import TextExtractor, clean_text
from bag.links import link
from bag.schemas import FileCapture, ItemUpdate, TextCapture, UrlCapture
from bag.storage import BlobStorage, UploadTooLarge
from bag.tokens import resolve_owner

logger = logging.getLogger("bag.legacy")

# Fixed namespace: the same format and key always give the same client capture ID.
NAMESPACE: Final = UUID("6f1d5c3e-8a4b-5d27-9c1e-0b7a2f4e6d90")
MAX_TEXT_BYTES: Final = 5 * 1024 * 1024
MAX_EXPORT_BYTES: Final = 512 * 1024 * 1024
MAX_PROBLEMS: Final = 20
NOTE_SUFFIXES: Final = frozenset({".md", ".markdown", ".txt", ".html", ".htm"})


class LegacyImportError(Exception):
    """The export cannot be read as the given format; the message is safe to print."""


@dataclass
class Entry:
    key: str
    kind: Literal["text", "url", "file"]
    content: str | None = None
    path: Path | None = None
    data: bytes | None = None
    filename: str | None = None
    title: str | None = None
    note: str | None = None
    tags: list[str] = field(default_factory=list)
    collections: list[str] = field(default_factory=list)
    captured_at: datetime | None = None
    attachments: list["Entry"] = field(default_factory=list)
    # Known to exceed the upload limit while reading (an ENEX resource); never stored.
    too_large: bool = False


# --- small helpers ----------------------------------------------------------------------------


def _name(value: str) -> str | None:
    value = " ".join(value.split())[:100].strip()
    return value or None


def _names(values: list[str]) -> list[str]:
    return sorted({name for value in values if (name := _name(value))})


def _epoch(value: str | int | float | None) -> datetime | None:
    """Seconds since 1970; milli- and microseconds are recognised by their size."""
    try:
        number = float(value) if value not in (None, "") else None  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if number is None or number <= 0:
        return None
    while number > 1e11:
        number /= 1000
    try:
        return datetime.fromtimestamp(number, UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _iso(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            # Evernote's compact form, always UTC: 20200131T081500Z.
            parsed = datetime.strptime(text, "%Y%m%dT%H%M%SZ")
        except ValueError:
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _html_text(markup: str) -> str | None:
    parser = TextExtractor()
    parser.feed(markup)
    parser.close()
    return clean_text(html.unescape("".join(parser.text)))


def _inside(base: Path, relative: str) -> Path | None:
    """A regular file named relative to `base`, never outside it and never a link."""
    if not relative or "\x00" in relative:
        return None
    candidate = base / relative
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if candidate.is_symlink() or not resolved.is_relative_to(base.resolve()):
        return None
    return resolved if resolved.is_file() else None


def _read_text(path: Path) -> str:
    if path.stat().st_size > MAX_EXPORT_BYTES:
        raise LegacyImportError(f"{path.name} is larger than the import limit")
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _csv_rows(path: Path, required: set[str], label: str) -> Iterator[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(_read_text(path)))
    headers = {name.strip().lower() for name in reader.fieldnames or []}
    if not required <= headers:
        missing = ", ".join(sorted(required - headers))
        raise LegacyImportError(f"Not a {label} CSV export: missing column(s) {missing}")
    for row in reader:
        yield {str(key).strip().lower(): (value or "").strip() for key, value in row.items()}


# --- browser bookmarks and Pocket's HTML export -----------------------------------------------

ROOT_MARKERS: Final = ("personal_toolbar_folder", "unfiled_bookmarks_folder")


class _Bookmarks(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.entries: list[Entry] = []
        self.folders: list[str | None] = []
        self._pending: str | None = None
        self._heading: list[str] | None = None
        self._heading_root = False
        self._link: dict[str, str | None] | None = None
        self._text: list[str] = []
        self._description: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): value for key, value in attrs}
        if tag in {"dt", "dl", "h3", "a"} or tag == "li":
            self._close_description()
        if tag == "h3":
            self._heading = []
            self._heading_root = any(marker in values for marker in ROOT_MARKERS)
        elif tag == "dl":
            self.folders.append(self._pending)
            self._pending = None
        elif tag == "a" and values.get("href"):
            self._link = values
            self._text = []
        elif tag == "dd" and self.entries:
            self._description = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "h3" and self._heading is not None:
            name = "".join(self._heading).strip()
            self._pending = None if self._heading_root else (name or None)
            self._heading = None
        elif tag == "dl":
            self._close_description()
            if self.folders:
                self.folders.pop()
        elif tag == "a" and self._link is not None:
            self._finish_link()

    def handle_data(self, data: str) -> None:
        if self._heading is not None:
            self._heading.append(data)
        elif self._link is not None:
            self._text.append(data)
        elif self._description is not None:
            self._description.append(data)

    def _finish_link(self) -> None:
        assert self._link is not None
        href = (self._link.get("href") or "").strip()
        folder = next((name for name in reversed(self.folders) if name), None)
        tags = re.split(r"[,|]", self._link.get("tags") or "")
        self.entries.append(
            Entry(
                key=href,
                kind="url",
                content=href,
                title=clean_text("".join(self._text), 500),
                tags=_names(tags),
                collections=[folder] if folder else [],
                captured_at=_epoch(self._link.get("add_date") or self._link.get("time_added")),
            )
        )
        self._link = None

    def _close_description(self) -> None:
        if self._description is not None and self.entries:
            note = clean_text("".join(self._description))
            if note:
                self.entries[-1].note = note
        self._description = None


def parse_bookmarks(path: Path) -> Iterator[Entry]:
    """Netscape bookmark HTML: Firefox, Chrome, Safari and Edge exports, Pocket's old HTML."""
    parser = _Bookmarks()
    parser.feed(_read_text(path))
    parser.close()
    if not parser.entries:
        raise LegacyImportError("No bookmarks found; is this a bookmark HTML export?")
    yield from parser.entries


# --- read-later services ----------------------------------------------------------------------


def parse_pocket(path: Path) -> Iterator[Entry]:
    """Pocket's CSV export (title, url, time_added, tags, status), or its older HTML."""
    if path.suffix.lower() in {".html", ".htm"}:
        yield from parse_bookmarks(path)
        return
    for row in _csv_rows(path, {"url"}, "Pocket"):
        yield Entry(
            key=row["url"],
            kind="url",
            content=row["url"],
            title=row.get("title") or None,
            tags=_names(row.get("tags", "").split("|")),
            captured_at=_epoch(row.get("time_added")),
        )


def parse_raindrop(path: Path) -> Iterator[Entry]:
    """Raindrop.io's CSV export."""
    for row in _csv_rows(path, {"url", "title"}, "Raindrop"):
        note = "\n\n".join(
            part for part in (row.get("note"), row.get("excerpt"), row.get("highlights")) if part
        )
        folder = row.get("folder", "")
        yield Entry(
            key=row.get("id") or row["url"],
            kind="url",
            content=row["url"],
            title=row.get("title") or None,
            note=note or None,
            tags=_names(row.get("tags", "").split(",")),
            collections=_names([folder]) if folder and folder.lower() != "unsorted" else [],
            captured_at=_iso(row.get("created")),
        )


INSTAPAPER_FOLDERS: Final = frozenset({"unread", "archive", "starred"})


def parse_instapaper(path: Path) -> Iterator[Entry]:
    """Instapaper's CSV export (URL, Title, Selection, Folder, Timestamp, optional Tags)."""
    for row in _csv_rows(path, {"url", "title"}, "Instapaper"):
        raw_tags = row.get("tags", "")
        try:
            tags = json.loads(raw_tags) if raw_tags.startswith("[") else raw_tags.split(",")
        except json.JSONDecodeError:
            tags = []
        folder = row.get("folder", "")
        yield Entry(
            key=row["url"],
            kind="url",
            content=row["url"],
            title=row.get("title") or None,
            note=row.get("selection") or None,
            tags=_names([str(tag) for tag in tags if isinstance(tag, str)]),
            collections=_names([folder]) if folder.lower() not in INSTAPAPER_FOLDERS else [],
            captured_at=_epoch(row.get("timestamp")),
        )


# --- note apps --------------------------------------------------------------------------------


def _attachment(base: Path, relative: str, key: str, entry: Entry) -> Entry | None:
    found = _inside(base, relative)
    if found is None:
        return None
    return Entry(
        key=key,
        kind="file",
        path=found,
        filename=found.name,
        tags=entry.tags,
        collections=entry.collections,
        captured_at=entry.captured_at,
    )


def parse_keep(path: Path) -> Iterator[Entry]:
    """Google Keep from Takeout: the `Keep` folder of JSON notes and their attachments."""
    if not path.exists():
        raise LegacyImportError("Path not found")
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    base = path if path.is_dir() else path.parent
    seen = False
    for file in files:
        try:
            note = json.loads(_read_text(file))
        except json.JSONDecodeError:
            continue
        if not isinstance(note, dict) or not ({"textContent", "listContent"} & note.keys()):
            continue
        seen = True
        if note.get("isTrashed"):
            continue
        lines = [str(note.get("textContent") or "")]
        for row in note.get("listContent") or []:
            if isinstance(row, dict):
                mark = "☑" if row.get("isChecked") else "☐"
                lines.append(f"{mark} {row.get('text', '')}")
        for annotation in note.get("annotations") or []:
            if isinstance(annotation, dict) and isinstance(annotation.get("url"), str):
                lines.append(annotation["url"])
        text = clean_text("\n".join(lines))
        title = clean_text(str(note.get("title") or ""), 500)
        entry = Entry(
            key=file.stem,
            kind="text",
            content=text or title,
            title=title if text else None,
            tags=_names(
                [str(label.get("name", "")) for label in note.get("labels") or [] if label]
            ),
            captured_at=_epoch(note.get("createdTimestampUsec"))
            or _epoch(note.get("userEditedTimestampUsec")),
        )
        for index, item in enumerate(note.get("attachments") or []):
            if isinstance(item, dict):
                found = _attachment(
                    base, str(item.get("filePath", "")), f"{file.stem}#{index}", entry
                )
                if found is not None:
                    found.title = title or None
                    entry.attachments.append(found)
        if entry.content or entry.attachments:
            yield entry
    if not seen:
        raise LegacyImportError("No Keep notes found; point to the Takeout `Keep` folder")


def _refuse_entities(path: Path) -> None:
    with path.open("rb") as source:
        prolog = source.read(64 * 1024)
    head = prolog.split(b"<en-export", 1)[0]
    if b"<!ENTITY" in head.upper():
        raise LegacyImportError("ENEX files with entity declarations are not imported")
    if b"<en-export" not in prolog:
        raise LegacyImportError("Not an Evernote export (.enex)")


def _enex_resource(element: ET.Element, parent: Entry, index: int, limit: int) -> Entry | None:
    data_element = element.find("data")
    if data_element is None or not data_element.text:
        return None
    encoded = "".join(data_element.text.split())
    if len(encoded) * 3 // 4 > limit:
        return Entry(key=f"{parent.key}#{index}", kind="file", too_large=True)
    try:
        data = base64.b64decode(encoded, validate=True)
    except ValueError:
        return None
    name = element.findtext("resource-attributes/file-name") or f"anhang-{index + 1}"
    return Entry(
        key=f"{parent.key}#{hashlib.sha256(data).hexdigest()[:16]}",
        kind="file",
        data=data,
        filename=name[:255],
        title=parent.title,
        tags=parent.tags,
        collections=parent.collections,
        captured_at=parent.captured_at,
    )


def parse_enex(path: Path, max_file_bytes: int = 50 * 1024 * 1024) -> Iterator[Entry]:
    """Evernote's .enex export: notes with tags, dates, source URL and attachments."""
    _refuse_entities(path)
    if path.stat().st_size > MAX_EXPORT_BYTES:
        raise LegacyImportError(f"{path.name} is larger than the import limit")
    try:
        for _, element in ET.iterparse(path, events=("end",)):  # noqa: S314
            if element.tag != "note":
                continue
            title = clean_text(element.findtext("title") or "", 500)
            content = element.findtext("content") or ""
            created = element.findtext("created") or ""
            text = _html_text(content) if content else None
            source = element.findtext("note-attributes/source-url")
            digest = hashlib.sha256(f"{title}\0{created}\0{content}".encode()).hexdigest()
            entry = Entry(
                key=digest[:32],
                kind="text",
                content=text or title,
                title=title if text else None,
                note=f"Quelle: {source}" if source else None,
                tags=_names([tag.text or "" for tag in element.findall("tag")]),
                captured_at=_iso(created),
            )
            for index, resource in enumerate(element.findall("resource")):
                attachment = _enex_resource(resource, entry, index, max_file_bytes)
                if attachment is not None:
                    entry.attachments.append(attachment)
            element.clear()
            if entry.content or entry.attachments:
                yield entry
    except ET.ParseError as exc:
        raise LegacyImportError("The ENEX file is not well-formed XML") from exc


FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
INLINE_TAG = re.compile(r"(?<![\w&#/])#([^\W\d][\w/-]{0,99})")


def _front_matter(text: str) -> tuple[dict[str, Any], str]:
    """A small YAML subset: `key: value`, `key: [a, b]` and `key:` followed by `- item`."""
    match = FRONT_MATTER.match(text)
    if match is None:
        return {}, text
    values: dict[str, Any] = {}
    current: str | None = None
    for line in match.group(1).splitlines():
        item = re.match(r"^\s+-\s+(.*)$", line)
        if item and current is not None:
            if not isinstance(values.get(current), list):
                values[current] = []
            values[current].append(item.group(1).strip().strip("\"'"))
            continue
        pair = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if not pair:
            continue
        current, raw = pair.group(1).lower(), pair.group(2).strip()
        if raw.startswith("[") and raw.endswith("]"):
            values[current] = [part.strip().strip("\"'") for part in raw[1:-1].split(",")]
        elif raw:
            values[current] = raw.strip("\"'")
    return values, text[match.end() :]


def parse_folder(path: Path) -> Iterator[Entry]:
    """A folder of notes: Obsidian vaults, Markdown and text files, Apple Notes HTML exports."""
    if not path.is_dir():
        raise LegacyImportError("Point to the folder that holds the notes")
    base = path.resolve()
    found = False
    for root, dirs, files in os.walk(base, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            file = Path(root) / name
            if name.startswith(".") or file.suffix.lower() not in NOTE_SUFFIXES:
                continue
            if file.is_symlink() or file.stat().st_size > MAX_TEXT_BYTES:
                continue
            found = True
            relative = file.relative_to(base)
            raw = file.read_text(encoding="utf-8-sig", errors="replace")
            meta: dict[str, Any] = {}
            if file.suffix.lower() in {".html", ".htm"}:
                title_match = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
                title = (
                    clean_text(html.unescape(title_match.group(1)), 500) if title_match else None
                )
                text = _html_text(raw)
            else:
                meta, body = _front_matter(raw)
                text = clean_text(body)
                title = clean_text(str(meta.get("title") or ""), 500) or None
            meta_tags = meta.get("tags") or []
            tags = [meta_tags] if isinstance(meta_tags, str) else list(meta_tags)
            if text and file.suffix.lower() not in {".html", ".htm"}:
                tags += INLINE_TAG.findall(text)
            stamp = _iso(meta.get("created") or meta.get("date"))
            yield Entry(
                key=relative.as_posix(),
                kind="text",
                content=text or title or file.stem,
                title=title or file.stem,
                tags=_names([str(tag).lstrip("#") for tag in tags]),
                collections=_names([relative.parts[0]]) if len(relative.parts) > 1 else [],
                captured_at=stamp or datetime.fromtimestamp(file.stat().st_mtime, UTC),
            )
    if not found:
        raise LegacyImportError("No .md, .txt or .html notes found in that folder")


URL_ONLY = re.compile(r"^https?://\S+$")


def _telegram_text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for part in value:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                text = str(part.get("text", ""))
                href = part.get("href")
                parts.append(f"{text} ({href})" if isinstance(href, str) and href != text else text)
        return "".join(parts)
    return ""


def parse_telegram(path: Path) -> Iterator[Entry]:
    """Telegram Desktop's JSON export of a chat, usually "Saved Messages" (`result.json`)."""
    file = path / "result.json" if path.is_dir() else path
    try:
        export = json.loads(_read_text(file))
    except (OSError, json.JSONDecodeError) as exc:
        raise LegacyImportError("Not a Telegram JSON export (result.json)") from exc
    messages = export.get("messages") if isinstance(export, dict) else None
    if not isinstance(messages, list):
        raise LegacyImportError("Not a Telegram JSON export (result.json)")
    base = file.parent
    for message in messages:
        if not isinstance(message, dict) or message.get("type") != "message":
            continue
        text = clean_text(_telegram_text(message.get("text"))) or ""
        forwarded = message.get("forwarded_from")
        stamp = _epoch(message.get("date_unixtime")) or _iso(message.get("date"))
        key = str(message.get("id"))
        entry = Entry(
            key=key,
            kind="url" if URL_ONLY.match(text) else "text",
            content=text or None,
            note=f"Weitergeleitet von {forwarded}" if isinstance(forwarded, str) else None,
            captured_at=stamp,
        )
        for index, name in enumerate(("photo", "file")):
            relative = message.get(name)
            if isinstance(relative, str):
                found = _attachment(base, relative, f"{key}#{index}", entry)
                if found is not None:
                    entry.attachments.append(found)
        if entry.content or entry.attachments:
            yield entry


Parser = Callable[[Path], Iterator[Entry]]
FORMATS: Final[dict[str, Parser]] = {
    "bookmarks": parse_bookmarks,
    "pocket": parse_pocket,
    "raindrop": parse_raindrop,
    "instapaper": parse_instapaper,
    "keep": parse_keep,
    "evernote": parse_enex,
    "markdown": parse_folder,
    "obsidian": parse_folder,
    "apple-notes": parse_folder,
    "telegram": parse_telegram,
}


# --- capture ----------------------------------------------------------------------------------


@dataclass
class Report:
    format: str
    read: int = 0
    created: int = 0
    existing: int = 0
    attachments: int = 0
    invalid: int = 0
    too_large: int = 0
    problems: list[str] = field(default_factory=list)

    def problem(self, entry: Entry, reason: str) -> None:
        self.invalid += 1
        if len(self.problems) < MAX_PROBLEMS:
            self.problems.append(f"{entry.key[:120]}: {reason}")

    def as_dict(self) -> dict[str, object]:
        return {
            "format": self.format,
            "read": self.read,
            "created": self.created,
            "existing": self.existing,
            "attachments": self.attachments,
            "invalid": self.invalid,
            "too_large": self.too_large,
            "problems": self.problems,
        }


def capture_id(fmt: str, key: str) -> UUID:
    # The three folder formats share one namespace, so a vault imported under either name
    # is still recognised.
    family = "folder" if FORMATS.get(fmt) is parse_folder else fmt
    return uuid5(NAMESPACE, f"{family}:{key}")


def _exists(settings: Settings, owner_id: UUID, client_id: UUID) -> UUID | None:
    with connection(settings) as conn:
        row = conn.execute(
            "SELECT id FROM item WHERE owner_id = %s AND client_capture_id = %s",
            (owner_id, client_id),
        ).fetchone()
    return row["id"] if row else None


def _store(
    settings: Settings,
    storage: BlobStorage,
    owner_id: UUID,
    fmt: str,
    entry: Entry,
    report: Report,
) -> UUID | None:
    client_id = capture_id(fmt, entry.key)
    found = _exists(settings, owner_id, client_id)
    if found is not None:
        report.existing += 1
        return found
    common: dict[str, Any] = {
        "source": f"import:{fmt}",
        "user_note": entry.note,
        "captured_at": entry.captured_at,
        "client_capture_id": client_id,
    }
    try:
        if entry.kind == "text":
            content = entry.content or ""
            if len(content.encode("utf-8")) > MAX_TEXT_BYTES:
                report.too_large += 1
                return None
            result = capture_text(settings, owner_id, TextCapture(content=content, **common))
        elif entry.kind == "url":
            result = capture_url(settings, owner_id, UrlCapture(url=entry.content or "", **common))
        else:
            if entry.too_large:
                report.too_large += 1
                return None
            if entry.path is not None and entry.path.stat().st_size > settings.max_upload_bytes:
                report.too_large += 1
                return None
            source = entry.path.open("rb") if entry.path else io.BytesIO(entry.data or b"")
            with source:
                result = capture_file(
                    settings,
                    owner_id,
                    FileCapture(**common),
                    source,
                    entry.filename or "anhang",
                    storage,
                )
    except ValidationError as exc:
        report.problem(entry, exc.errors()[0].get("msg", "invalid"))
        return None
    except UploadTooLarge:
        report.too_large += 1
        return None
    except HTTPException as exc:
        report.problem(entry, str(exc.detail))
        return None
    changes: dict[str, object] = {}
    if entry.title:
        changes["title"] = entry.title[:500]
    if entry.tags:
        changes["tags"] = entry.tags[:100]
    if entry.collections:
        changes["collections"] = entry.collections[:100]
    if changes:
        try:
            update_item(settings, owner_id, result.id, ItemUpdate.model_validate(changes))
        except ValidationError as exc:
            report.problem(entry, f"kept without title or tags: {exc.errors()[0].get('msg')}")
    report.created += 1
    return result.id


def import_legacy(
    settings: Settings,
    storage: BlobStorage,
    fmt: str,
    path: Path,
    owner_id: UUID | None = None,
    *,
    dry_run: bool = False,
) -> dict[str, object]:
    """Import an old export; returns counts and the first problems, never content."""
    parser = FORMATS.get(fmt)
    if parser is None:
        raise LegacyImportError(f"Unknown format {fmt!r}; known: {', '.join(sorted(FORMATS))}")
    if not path.exists():
        raise LegacyImportError("Path not found")
    with connection(settings) as conn:
        owner = resolve_owner(conn, owner_id)
    report = Report(fmt)
    for entry in parser(path):
        report.read += 1
        if dry_run:
            report.attachments += len(entry.attachments)
            continue
        parent = _store(settings, storage, owner, fmt, entry, report)
        for attachment in entry.attachments:
            child = _store(settings, storage, owner, fmt, attachment, report)
            if child is None:
                continue
            report.attachments += 1
            if parent is not None and child != parent:
                try:
                    link(settings, owner, parent, child)
                except HTTPException:
                    # One of the two is in the trash; the import does not revive it.
                    continue
    logger.info(
        "legacy_imported",
        extra={"owner_id": owner, "count": report.created, "status": fmt},
    )
    return report.as_dict()

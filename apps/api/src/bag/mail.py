"""E-mail to the Bag (vision C-05, ADR-0044).

An IMAP folder (default `Bag`) is read over TLS. Every unseen message from an allowed
sender is stored as a mail item: the original `.eml` is the item's original, and each
attachment becomes a file item of its own, linked to the mail. Messages are marked seen
afterwards; a message ID-derived client capture ID keeps a retried run from creating
anything twice. Senders that are not allowed, and oversized messages, are only marked
seen and counted, never stored. Nothing about a message's content or addresses is logged.
"""

import hashlib
import imaplib
import io
import logging
import re
import ssl
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final, Protocol
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import ValidationError

from bag.capture import capture_file
from bag.config import Settings
from bag.db import connection
from bag.links import link
from bag.mailparse import allowed_senders, parse_mail
from bag.schemas import FileCapture
from bag.storage import BlobStorage, UploadTooLarge
from bag.tokens import resolve_owner

logger = logging.getLogger("bag.mail")

NAMESPACE: Final = UUID("2b0f7a54-61c3-5e8d-a0b2-9f3c4d1e7a60")
TIMEOUT_SECONDS: Final = 30
SOURCE: Final = "mail"


def enabled(settings: Settings) -> bool:
    return bool(
        settings.mail_imap_host
        and settings.mail_imap_user
        and settings.mail_imap_password
        and allowed_senders(settings.mail_allowed_senders)
    )


@dataclass
class Ingested:
    status: str  # stored, existing, rejected, unreadable
    item_id: UUID | None = None
    attachments: int = 0
    too_large: int = 0


def _filename(subject: str | None) -> str:
    base = re.sub(r"[\x00-\x1f/\\\\:*?\"<>|]+", " ", subject or "").strip(" .")[:120]
    return f"{base or 'E-Mail'}.eml"


def _exists(settings: Settings, owner_id: UUID, client_id: UUID) -> UUID | None:
    with connection(settings) as conn:
        row = conn.execute(
            "SELECT id FROM item WHERE owner_id = %s AND client_capture_id = %s",
            (owner_id, client_id),
        ).fetchone()
    return row["id"] if row else None


def ingest(settings: Settings, storage: BlobStorage, owner_id: UUID, raw: bytes) -> Ingested:
    """Store one raw message if its sender is allowed; attachments become linked items."""
    try:
        mail = parse_mail(raw)
    except ValueError:
        return Ingested("unreadable")
    if mail.sender is None or mail.sender not in allowed_senders(settings.mail_allowed_senders):
        return Ingested("rejected")
    key = mail.message_id or hashlib.sha256(raw).hexdigest()
    client_id = uuid5(NAMESPACE, key)
    found = _exists(settings, owner_id, client_id)
    status = "existing" if found else "stored"
    if found is None:
        try:
            result = capture_file(
                settings,
                owner_id,
                FileCapture(source=SOURCE, captured_at=mail.date, client_capture_id=client_id),
                io.BytesIO(raw),
                _filename(mail.subject),
                storage,
            )
        except UploadTooLarge:
            return Ingested("rejected", too_large=1)
        found = result.id
    outcome = Ingested(status, found)
    for index, attachment in enumerate(mail.attachments):
        digest = hashlib.sha256(attachment.data).hexdigest()
        child_id = uuid5(NAMESPACE, f"{key}#{index}:{digest}")
        child = _exists(settings, owner_id, child_id)
        if child is None:
            if len(attachment.data) > settings.max_upload_bytes:
                outcome.too_large += 1
                continue
            try:
                child = capture_file(
                    settings,
                    owner_id,
                    FileCapture(source=SOURCE, captured_at=mail.date, client_capture_id=child_id),
                    io.BytesIO(attachment.data),
                    attachment.filename,
                    storage,
                ).id
            except (UploadTooLarge, HTTPException, ValidationError):
                outcome.too_large += 1
                continue
        outcome.attachments += 1
        try:
            link(settings, owner_id, found, child)
        except HTTPException:
            # One of them is in the trash; the mail run does not revive it.
            continue
    return outcome


class Mailbox(Protocol):
    """The part of `imaplib.IMAP4` the fetcher uses (a fake in tests)."""

    def login(self, user: str, password: str) -> Any: ...
    def select(self, mailbox: str = ..., readonly: bool = ...) -> Any: ...
    def uid(self, command: str, *args: Any) -> Any: ...
    def logout(self) -> Any: ...


def connect(settings: Settings) -> Mailbox:
    """A TLS connection to the configured IMAP server; certificates are always verified."""
    assert settings.mail_imap_host is not None
    context = ssl.create_default_context()
    if settings.mail_imap_security == "starttls":
        box = imaplib.IMAP4(settings.mail_imap_host, settings.mail_imap_port, TIMEOUT_SECONDS)
        box.starttls(context)
        return box
    return imaplib.IMAP4_SSL(
        settings.mail_imap_host,
        settings.mail_imap_port,
        ssl_context=context,
        timeout=TIMEOUT_SECONDS,
    )


def _quoted(folder: str) -> str:
    return '"' + folder.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _size(response: Any) -> int | None:
    for part in response if isinstance(response, list) else []:
        text = part.decode("ascii", "replace") if isinstance(part, bytes) else ""
        match = re.search(r"RFC822\.SIZE (\d+)", text)
        if match:
            return int(match.group(1))
    return None


def _body(response: Any) -> bytes | None:
    for part in response if isinstance(response, list) else []:
        if isinstance(part, tuple) and len(part) == 2 and isinstance(part[1], bytes):
            return part[1]
    return None


def fetch_mail(
    settings: Settings,
    storage: BlobStorage,
    owner_id: UUID | None = None,
    open_mailbox: Callable[[Settings], Mailbox] = connect,
) -> dict[str, int]:
    """Read unseen messages from the folder once; returns counts, never content."""
    counts = dict.fromkeys(
        ("stored", "existing", "rejected", "unreadable", "too_large", "attachments"), 0
    )
    if not enabled(settings):
        return counts
    assert settings.mail_imap_user is not None and settings.mail_imap_password is not None
    with connection(settings) as conn:
        owner = resolve_owner(conn, owner_id)
    box = open_mailbox(settings)
    try:
        box.login(settings.mail_imap_user, settings.mail_imap_password.get_secret_value())
        status, _ = box.select(_quoted(settings.mail_imap_folder))
        if status != "OK":
            raise imaplib.IMAP4.error("Folder not found")
        status, data = box.uid("SEARCH", None, "UNSEEN")
        uids = data[0].split()[: settings.mail_batch] if status == "OK" and data else []
        for uid in uids:
            status, data = box.uid("FETCH", uid, "(RFC822.SIZE)")
            size = _size(data) if status == "OK" else None
            if size is None or size > settings.mail_max_bytes:
                counts["too_large" if size else "unreadable"] += 1
                box.uid("STORE", uid, "+FLAGS", "(\\Seen)")
                continue
            status, data = box.uid("FETCH", uid, "(BODY.PEEK[])")
            raw = _body(data) if status == "OK" else None
            if raw is None:
                counts["unreadable"] += 1
                continue
            result = ingest(settings, storage, owner, raw)
            counts[result.status] += 1
            counts["attachments"] += result.attachments
            counts["too_large"] += result.too_large
            # Seen only after the item is committed: a crash before this repeats the
            # message, and its client capture ID makes the repeat create nothing.
            box.uid("STORE", uid, "+FLAGS", "(\\Seen)")
    finally:
        try:
            box.logout()
        except (imaplib.IMAP4.error, OSError):
            pass
    logger.info(
        "mail_fetched",
        extra={"count": counts["stored"], "status": "ok", "removed": counts["rejected"]},
    )
    return counts


class MailLoop:
    """Polls the mail folder inside the worker every `mail_poll_minutes`."""

    def __init__(self, settings: Settings, storage: BlobStorage) -> None:
        self.settings = settings
        self.storage = storage

    def run_forever(self, stop: threading.Event) -> None:
        interval = self.settings.mail_poll_minutes * 60
        if interval <= 0 or not enabled(self.settings):
            return
        while not stop.wait(interval):
            try:
                fetch_mail(self.settings, self.storage)
            except (imaplib.IMAP4.error, OSError, ssl.SSLError):
                logger.warning("mail_unavailable")
            except Exception:  # noqa: BLE001 - mail must never take the worker down
                logger.error("mail_failed")

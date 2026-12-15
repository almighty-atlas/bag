"""Reading stored e-mails (.eml) safely: headers, body text, HTML part, attachments (ADR-0044).

Pure functions over bytes; nothing here touches the database or the network. Mail is
untrusted input: the HTML part is never rendered except as a sandboxed snapshot, and only
bounded plain text leaves this module.
"""

import html
import re
from dataclasses import dataclass, field
from datetime import datetime
from email import policy
from email.message import EmailMessage, MIMEPart
from email.parser import BytesParser
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from typing import Final

from bag.fetch import TextExtractor, clean_text

MAX_HEADER_CHARS: Final = 500
MAX_ADDRESSES: Final = 20


@dataclass
class Attachment:
    filename: str
    data: bytes
    mime_type: str


@dataclass
class Mail:
    sender: str | None
    sender_name: str | None
    recipients: list[str]
    subject: str | None
    date: datetime | None
    message_id: str | None
    text: str | None
    html: str | None
    attachments: list[Attachment] = field(default_factory=list)


def _header(message: EmailMessage, name: str) -> str | None:
    try:
        value = message.get(name)
    except (ValueError, TypeError, IndexError):
        # A malformed header is left out, never fatal.
        return None
    if value is None:
        return None
    return clean_text(str(value), MAX_HEADER_CHARS)


def _html_text(markup: str) -> str | None:
    parser = TextExtractor()
    parser.feed(markup)
    parser.close()
    return clean_text(html.unescape("".join(parser.text)))


def _content(part: MIMEPart) -> str | None:
    try:
        value = part.get_content()
    except (LookupError, ValueError, AssertionError, UnicodeError):
        payload = part.get_payload(decode=True)
        value = payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else None
    return value if isinstance(value, str) else None


def _leaves(part: EmailMessage) -> list[EmailMessage]:
    """Leaf parts; a nested message stays whole and is never opened here."""
    if part.get_content_type() == "message/rfc822" or not part.is_multipart():
        return [part]
    leaves: list[EmailMessage] = []
    for sub in part.iter_parts():
        if isinstance(sub, EmailMessage):
            leaves += _leaves(sub)
    return leaves


def _attachments(message: EmailMessage, body: set[int]) -> list[Attachment]:
    found: list[Attachment] = []
    for part in _leaves(message):
        if id(part) in body or part is message:
            continue
        mime = part.get_content_type()
        disposition = part.get_content_disposition()
        filename = part.get_filename()
        # Images embedded in the HTML (cid:) are part of the mail, not attachments.
        if disposition == "inline" and part.get("Content-ID") and mime.startswith("image/"):
            continue
        if disposition is None and filename is None and mime != "message/rfc822":
            continue
        if mime == "message/rfc822":
            # A mail forwarded as attachment becomes a mail item of its own.
            inner = part.get_payload()
            nested = inner[0] if isinstance(inner, list) and inner else None
            if not isinstance(nested, EmailMessage):
                continue
            data = nested.as_bytes(policy=policy.default)
            filename = filename or f"{_header(nested, 'Subject') or 'Nachricht'}.eml"
        else:
            payload = part.get_payload(decode=True)
            data = payload if isinstance(payload, bytes) else b""
        if not data:
            continue
        name = (filename or f"anhang-{len(found) + 1}").replace("/", "_").replace("\\", "_")
        found.append(Attachment(name.strip()[:255] or "anhang", data, mime))
    return found


def parse_mail(raw: bytes, *, with_attachments: bool = True) -> Mail:
    """Parse one message; raises ValueError when it is not a readable mail."""
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw)
    except (TypeError, ValueError, IndexError, LookupError) as exc:
        raise ValueError("Not a readable e-mail") from exc
    assert isinstance(message, EmailMessage)
    sender_name, sender = parseaddr(_header(message, "From") or "")
    recipients = [
        address.lower()
        for _, address in getaddresses([_header(message, name) or "" for name in ("To", "Cc")])[
            :MAX_ADDRESSES
        ]
        if address
    ]
    date = None
    raw_date = _header(message, "Date")
    if raw_date:
        try:
            date = parsedate_to_datetime(raw_date)
        except (TypeError, ValueError, IndexError):
            date = None
        if date is not None and date.tzinfo is None:
            date = None
    body: set[int] = set()
    plain = message.get_body(preferencelist=("plain",))
    rich = message.get_body(preferencelist=("html",))
    text = None
    markup = None
    if plain is not None:
        body.add(id(plain))
        text = clean_text(_content(plain) or "")
    if rich is not None:
        body.add(id(rich))
        markup = _content(rich)
        if not text and markup:
            text = _html_text(markup)
    return Mail(
        sender=sender.lower() or None,
        sender_name=clean_text(sender_name, 200) if sender_name else None,
        recipients=recipients,
        subject=_header(message, "Subject"),
        date=date,
        message_id=_header(message, "Message-ID"),
        text=text,
        html=markup,
        attachments=_attachments(message, body) if with_attachments else [],
    )


def searchable_text(mail: Mail) -> str:
    """The text a mail item is found by: sender, recipients, subject, then the body."""
    lines = []
    if mail.sender:
        lines.append(
            f"Von: {mail.sender_name} <{mail.sender}>"
            if mail.sender_name
            else f"Von: {mail.sender}"
        )
    if mail.recipients:
        lines.append("An: " + ", ".join(mail.recipients))
    if mail.subject:
        lines.append(f"Betreff: {mail.subject}")
    if mail.attachments:
        lines.append("Anhänge: " + ", ".join(a.filename for a in mail.attachments))
    head = "\n".join(lines)
    return f"{head}\n\n{mail.text}" if mail.text else head


ADDRESS: Final = re.compile(r"^[^@\s]+@[^@\s]+$")


def allowed_senders(value: str) -> frozenset[str]:
    return frozenset(
        part.strip().lower() for part in value.split(",") if ADDRESS.match(part.strip())
    )

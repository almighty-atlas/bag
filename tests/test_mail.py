"""E-mail to the Bag: IMAP folder, allowlisted senders, linked attachments (C-05, ADR-0044)."""

import imaplib
import threading
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime
from typing import Any, cast

import pytest
from bag.config import Settings
from bag.db import connection
from bag.mail import MailLoop, enabled, fetch_mail, ingest
from bag.mailparse import allowed_senders, parse_mail, searchable_text
from bag.processors import looks_like_mail, sniff_mime
from bag.storage import FileSystemStorage
from bag.worker import Worker
from fastapi.testclient import TestClient
from helpers import PDF, PNG, drain
from pydantic import SecretStr
from test_search_fields import found

ME = "ich@example.org"
SENT = datetime(2026, 3, 14, 9, 30, tzinfo=UTC)


def booking(
    sender: str = ME,
    message_id: str = "<buchung-1@example.org>",
    subject: str = "Hotelbuchung Lissabon",
) -> bytes:
    message = EmailMessage()
    message["From"] = f"Ich Selbst <{sender}>"
    message["To"] = "bag@example.org"
    message["Cc"] = "Partner <partner@example.org>"
    message["Subject"] = subject
    message["Date"] = format_datetime(SENT)
    message["Message-ID"] = message_id
    message.set_content("Buchungsnummer 4711\nAnreise am Freitag, Zimmer mit Blick auf den Fluss.")
    message.add_alternative(
        '<html><body><p>Buchungsnummer <b>4711</b></p><img src="cid:logo">'
        '<img src="https://tracker.example/pixel.gif"><script>alert(1)</script></body></html>',
        subtype="html",
    )
    html_part = cast(list[EmailMessage], message.get_payload())[1]
    html_part.add_related(PNG, "image", "png", cid="<logo>")
    message.add_attachment(PDF, maintype="application", subtype="pdf", filename="rechnung.pdf")
    forwarded = EmailMessage()
    forwarded["From"] = "hotel@example.net"
    forwarded["Subject"] = "Ihre Reservierung"
    forwarded["Date"] = format_datetime(SENT)
    forwarded.set_content("Wir freuen uns auf Ihren Besuch und das Frühstück.")
    message.add_attachment(forwarded)
    return message.as_bytes()


# --- parsing (no database) --------------------------------------------------------------------


def test_mail_is_recognised_by_its_headers() -> None:
    raw = booking()
    assert looks_like_mail(raw[:8192]) and sniff_mime(raw[:8192]) == "message/rfc822"
    assert not looks_like_mail(b"Hallo Welt\nFrom: niemand")
    assert not looks_like_mail(b"From: a@b.c\n\nnur From")
    assert sniff_mime(b"Notiz: kein Mail-Header\nZweite Zeile") == "text/plain"
    # A header block longer than the sample still counts.
    long_head = b"Received: x\n" * 1000 + b"From: a@b.c\nSubject: s\n\nbody"
    assert looks_like_mail(long_head[:8192]) is False
    long_head = b"From: a@b.c\nSubject: s\n" + b"Received: from x\n\tby y\n" * 600
    assert looks_like_mail(long_head[:8192])


def test_parsing_reads_envelope_body_and_attachments() -> None:
    mail = parse_mail(booking())
    assert mail.sender == ME and mail.sender_name == "Ich Selbst"
    assert mail.recipients == ["bag@example.org", "partner@example.org"]
    assert mail.subject == "Hotelbuchung Lissabon" and mail.date == SENT
    assert mail.message_id == "<buchung-1@example.org>"
    assert mail.text == "Buchungsnummer 4711\nAnreise am Freitag, Zimmer mit Blick auf den Fluss."
    assert mail.html is not None and "<b>4711</b>" in mail.html
    # The inline logo belongs to the HTML; the PDF and the forwarded mail are attachments.
    assert [(a.filename, a.mime_type) for a in mail.attachments] == [
        ("rechnung.pdf", "application/pdf"),
        ("Ihre Reservierung.eml", "message/rfc822"),
    ]
    assert mail.attachments[0].data == PDF
    assert parse_mail(mail.attachments[1].data).subject == "Ihre Reservierung"
    text = searchable_text(mail)
    assert text.startswith("Von: Ich Selbst <ich@example.org>\nAn: bag@example.org")
    assert "Betreff: Hotelbuchung Lissabon" in text and "Anhänge: rechnung.pdf" in text


def test_html_only_and_hostile_mail() -> None:
    message = EmailMessage()
    message["From"] = ME
    message["Subject"] = "Nur HTML"
    message["Date"] = "kein Datum"
    message.set_content("<p>Hallo <i>Welt</i></p><script>x()</script>", subtype="html")
    mail = parse_mail(message.as_bytes())
    assert mail.text == "Hallo Welt" and mail.date is None
    evil = EmailMessage()
    evil["From"] = ME
    evil["Subject"] = "Pfad"
    evil.set_content("x")
    evil.add_attachment(
        b"data", maintype="application", subtype="octet-stream", filename="../../etc/passwd"
    )
    assert parse_mail(evil.as_bytes()).attachments[0].filename == ".._.._etc_passwd"
    assert allowed_senders(" Ich@Example.org, kaputt, b@c.de ") == {"ich@example.org", "b@c.de"}


# --- into the Bag ------------------------------------------------------------------------------


@pytest.fixture
def mailing(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "mail_imap_host": "imap.example.org",
            "mail_imap_user": "bag",
            "mail_imap_password": SecretStr("geheim"),
            "mail_allowed_senders": f"{ME}, zweite@example.org",
        }
    )


def items(settings: Settings) -> list[dict[str, Any]]:
    with connection(settings) as conn:
        return list(
            conn.execute(
                "SELECT id, kind, source, title, mime_type, original_filename, captured_at "
                "FROM item ORDER BY created_at, id"
            ).fetchall()
        )


@pytest.mark.integration
def test_an_allowed_mail_becomes_an_item_with_linked_attachments(
    mailing: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    storage = FileSystemStorage(mailing.storage_path)
    owner = client.get("/api/v1/session", headers=headers).json()["owner_id"]
    raw = booking()
    result = ingest(mailing, storage, owner, raw)
    assert (result.status, result.attachments) == ("stored", 2)
    drain(Worker(mailing, storage))

    mail, pdf, forwarded = items(mailing)
    assert mail["source"] == "mail" and mail["mime_type"] == "message/rfc822"
    assert mail["original_filename"] == "Hotelbuchung Lissabon.eml"
    assert mail["title"] == "Hotelbuchung Lissabon" and mail["captured_at"] == SENT
    assert pdf["kind"] == "document" and pdf["original_filename"] == "rechnung.pdf"
    assert forwarded["title"] == "Ihre Reservierung" and forwarded["mime_type"] == "message/rfc822"
    assert found(client, headers, "buchungsnummer") == [str(mail["id"])]
    assert found(client, headers, "frühstück") == [str(forwarded["id"])]
    assert set(found(client, headers, "art:mail")) == {str(mail["id"]), str(forwarded["id"])}
    linked = client.get(f"/api/v1/items/{mail['id']}/links", headers=headers).json()["items"]
    assert {row["id"] for row in linked} == {str(pdf["id"]), str(forwarded["id"])}

    detail = client.get(f"/api/v1/items/{mail['id']}", headers=headers).json()
    assert detail["mail"]["sender"] == ME and detail["mail"]["html"] is True
    assert detail["mail"]["attachments"] == ["rechnung.pdf", "Ihre Reservierung.eml"]
    assert detail["language"] == "de"
    # The HTML body is a sandboxed snapshot; the original .eml stays a download.
    view = client.get(f"/api/v1/items/{mail['id']}/snapshot", headers=headers)
    assert view.headers["content-security-policy"] == "sandbox" and "<b>4711</b>" in view.text
    original = client.get(f"/api/v1/items/{mail['id']}/content", headers=headers)
    assert original.content == raw

    # The same message again (a retried run, new MIME boundaries) creates nothing.
    again = ingest(mailing, storage, owner, booking())
    assert (again.status, again.attachments) == ("existing", 2)
    assert len(items(mailing)) == 3


@pytest.mark.integration
def test_unknown_senders_and_unreadable_mail_are_not_stored(
    mailing: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    storage = FileSystemStorage(mailing.storage_path)
    owner = client.get("/api/v1/session", headers=headers).json()["owner_id"]
    assert (
        ingest(mailing, storage, owner, booking(sender="fremd@evil.example")).status == "rejected"
    )
    assert ingest(mailing, storage, owner, b"\x00\x01kein mail").status == "rejected"
    small = mailing.model_copy(update={"max_upload_bytes": 1000})
    assert ingest(small, storage, owner, booking()).status == "rejected"
    assert items(mailing) == []


class FakeMailbox:
    """Just enough IMAP: a folder of messages with flags."""

    def __init__(self, messages: dict[bytes, bytes], folder: str = '"Bag"') -> None:
        self.messages = messages
        self.folder = folder
        self.seen: set[bytes] = set()
        self.calls: list[str] = []

    def login(self, user: str, password: str) -> Any:
        self.calls.append(f"login {user}")
        return "OK", [b""]

    def select(self, mailbox: str = "INBOX", readonly: bool = False) -> Any:
        self.calls.append(f"select {mailbox}")
        return ("OK", [b"1"]) if mailbox == self.folder else ("NO", [b"no such folder"])

    def uid(self, command: str, *args: Any) -> Any:
        if command == "SEARCH":
            unseen = [uid for uid in self.messages if uid not in self.seen]
            return "OK", [b" ".join(unseen)]
        uid = args[0]
        if command == "FETCH" and args[1] == "(RFC822.SIZE)":
            return "OK", [b"%s (UID %s RFC822.SIZE %d)" % (uid, uid, len(self.messages[uid]))]
        if command == "FETCH":
            return "OK", [(b"%s (UID %s BODY[] {n}" % (uid, uid), self.messages[uid]), b")"]
        if command == "STORE":
            self.seen.add(uid)
            return "OK", [b""]
        raise AssertionError(command)

    def logout(self) -> Any:
        self.calls.append("logout")
        return "BYE", [b""]


@pytest.mark.integration
def test_the_folder_is_read_once_and_marked_seen(
    mailing: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    storage = FileSystemStorage(mailing.storage_path)
    huge = booking(message_id="<gross@example.org>") + b"x" * 2000
    box = FakeMailbox(
        {
            b"1": booking(),
            b"2": booking(sender="spam@evil.example", message_id="<spam@x>"),
            b"3": huge,
            b"4": booking(message_id="<zwei@example.org>", subject="Konzertkarten"),
        }
    )
    limited = mailing.model_copy(update={"mail_max_bytes": len(huge) - 1})
    counts = fetch_mail(limited, storage, open_mailbox=lambda _: box)
    assert counts == {
        "stored": 2,
        "existing": 0,
        "rejected": 1,
        "unreadable": 0,
        "too_large": 1,
        "attachments": 4,
    }
    assert box.seen == {b"1", b"2", b"3", b"4"}
    assert box.calls == ["login bag", 'select "Bag"', "logout"]
    assert fetch_mail(limited, storage, open_mailbox=lambda _: box)["stored"] == 0

    elsewhere = FakeMailbox({}, folder='"Andere"')
    with pytest.raises(imaplib.IMAP4.error):
        fetch_mail(mailing, storage, open_mailbox=lambda _: elsewhere)
    assert elsewhere.calls[-1] == "logout"
    # Without an allowlist nothing is read at all.
    open_list = mailing.model_copy(update={"mail_allowed_senders": ""})
    assert not enabled(open_list)
    assert fetch_mail(open_list, storage, open_mailbox=lambda _: box)["stored"] == 0


@pytest.mark.integration
def test_the_worker_loop_and_cli(
    settings: Settings,
    headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from bag.cli import main

    MailLoop(settings, FileSystemStorage(settings.storage_path)).run_forever(threading.Event())
    monkeypatch.setattr("sys.argv", ["bag", "mail-fetch"])
    with pytest.raises(SystemExit) as exited:
        main()
    assert exited.value.code == 1 and "BAG_MAIL_IMAP_HOST" in capsys.readouterr().err

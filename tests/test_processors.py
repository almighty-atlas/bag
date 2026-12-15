import io
import os
import threading
from pathlib import Path

import pytest
from bag.config import Settings
from bag.ids import uuid7
from bag.processors import (
    MAX_EXTRACTED_BYTES,
    ProcessingItem,
    ProcessorError,
    detect_language,
    image_dimensions,
    kind_for,
    language,
    looks_like_text,
    mime_detect,
    pdf_text,
    sniff_mime,
    text_extract,
)
from bag.storage import FileSystemStorage, StoredBlob
from bag.worker import Worker
from helpers import BROKEN_PDF, PDF, PDF_TEXT, build_pdf
from pydantic import SecretStr


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        (b"", False),
        (b"hello world\n\tindented\r\n", True),
        ("Grüße 💼 日本語".encode(), True),
        ("Grüße".encode()[:-1], True),  # cut inside a multi-byte sequence
        (b"\xff\xfe\x00\x00", False),
        (b"text\x00with nul", False),
        (b"\x1b[0m escape", False),
        (b"del\x7f", False),
    ],
)
def test_looks_like_text(sample: bytes, expected: bool) -> None:
    assert looks_like_text(sample) is expected


def test_sniff_and_kind() -> None:
    assert sniff_mime(PDF) == "application/pdf" and kind_for("application/pdf") == "document"
    assert sniff_mime(b"plain") == "text/plain" and kind_for("text/plain") == "file"
    assert sniff_mime(b"\x00\x01\x02") == "application/octet-stream"
    assert kind_for("image/png") == "image"


def stored(storage: FileSystemStorage, data: bytes) -> StoredBlob:
    return storage.put(io.BytesIO(data), len(data) + 1)


def file_item(
    blob: StoredBlob | None, kind: str = "file", content: str | None = None
) -> ProcessingItem:
    return ProcessingItem(uuid7(), uuid7(), kind, None, content, blob)


def test_processors_without_database(tmp_path: Path) -> None:
    storage = FileSystemStorage(tmp_path)
    text = file_item(None, "text", "Original")
    assert mime_detect(text, storage).updates == {"mime_type": "text/plain"}
    assert text_extract(text, storage).updates == {"extracted_text": "Original"}
    url = file_item(None, "url", "https://example.org")
    assert mime_detect(url, storage).status == text_extract(url, storage).status == "skipped"

    pdf = file_item(stored(storage, PDF), "image")
    assert mime_detect(pdf, storage).updates == {"mime_type": "application/pdf", "kind": "document"}
    assert text_extract(pdf, storage).status == "skipped"

    # Kind set by a future client is preserved; only file kinds are re-derived.
    code = file_item(stored(storage, b"print('hi')\n"), "code")
    assert mime_detect(code, storage).updates == {"mime_type": "text/plain"}

    late_nul = file_item(stored(storage, b"a" * 9000 + b"\x00"))
    assert text_extract(late_nul, storage).status == "skipped"
    late_invalid = file_item(stored(storage, b"a" * 9000 + b"\xff"))
    assert text_extract(late_invalid, storage).status == "skipped"

    long_text = "Zeile ü\n" * (MAX_EXTRACTED_BYTES // 8 + 10)
    outcome = text_extract(file_item(stored(storage, long_text.encode())), storage)
    extracted = outcome.updates["extracted_text"]
    assert extracted is not None and long_text.startswith(extracted)
    assert len(extracted.encode()) <= MAX_EXTRACTED_BYTES
    assert outcome.metadata["truncated"] is True

    missing = file_item(StoredBlob("0" * 64, 1, "00/00/" + "0" * 64))
    with pytest.raises(ProcessorError) as error:
        mime_detect(missing, storage)
    assert error.value.retryable


GERMAN = "Die Tasche ist voll, und wir haben noch nicht alles aus dem Keller geholt."
ENGLISH = "The bag is full, and we have not yet fetched everything from the basement."


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (GERMAN, "de"),
        (ENGLISH, "en"),
        ("", None),
        ("Tasche", None),
        ("der die das", "de"),
        ("the a an", "en"),
        (GERMAN + " " + ENGLISH, None),
        ("https://example.org/path?query=1", None),
        ("DER DIE DAS UND", "de"),
        ("x" * 50_000 + " " + GERMAN, None),  # only the first characters are inspected
    ],
)
def test_detect_language(text: str, expected: str | None) -> None:
    assert detect_language(text) == expected


def test_language_processor_respects_user_choice(tmp_path: Path) -> None:
    storage = FileSystemStorage(tmp_path)
    assert language(file_item(None, "text", GERMAN), storage).updates == {"language": "de"}
    outcome = language(file_item(stored(storage, ENGLISH.encode())), storage)
    assert outcome.updates == {"language": "en"} and outcome.metadata == {"detected": "en"}
    assert language(file_item(stored(storage, PDF)), storage).status == "skipped"
    assert language(file_item(None, "url", "https://example.org/die-der-das"), storage).status == (
        "skipped"
    )
    ambiguous = language(file_item(None, "text", "Tasche"), storage)
    assert ambiguous.status == "skipped" and ambiguous.metadata == {"detected": None}
    chosen = ProcessingItem(
        uuid7(), uuid7(), "text", None, ENGLISH, None, {"language": {"user": True}}
    )
    assert language(chosen, storage).status == "skipped"


def test_pdf_text_extracts_and_fails_cleanly(tmp_path: Path) -> None:
    storage = FileSystemStorage(tmp_path)
    good = pdf_text(file_item(stored(storage, PDF), "document"), storage)
    assert good.status == "succeeded" and good.updates == {"extracted_text": PDF_TEXT}
    assert good.metadata == {
        "pages": 1,
        "truncated": False,
        "extracted_bytes": len(PDF_TEXT),
        "page_starts": [0],
    }
    with pytest.raises(ProcessorError) as error:
        pdf_text(file_item(stored(storage, BROKEN_PDF), "document"), storage)
    assert not error.value.retryable
    assert pdf_text(file_item(stored(storage, b"plain text"), "file"), storage).status == "skipped"
    assert pdf_text(file_item(None, "text", "x"), storage).status == "skipped"
    # Language detection falls back to text another processor extracted.
    german = ProcessingItem(
        uuid7(), uuid7(), "document", "application/pdf", None, stored(storage, PDF), {}, GERMAN
    )
    assert language(german, storage).updates == {"language": "de"}


def test_image_dimensions_from_headers() -> None:
    png = (
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\x0dIHDR"
        + (640).to_bytes(4, "big")
        + (480).to_bytes(4, "big")
    )
    gif = b"GIF89a" + (320).to_bytes(2, "little") + (200).to_bytes(2, "little")
    jpeg = (
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        b"\xff\xc0\x00\x11\x08" + (100).to_bytes(2, "big") + (250).to_bytes(2, "big") + b"\x03"
    )
    webp_x = (
        b"RIFF\x00\x00\x00\x00WEBPVP8X"
        + b"\x00" * 8
        + (799).to_bytes(3, "little")
        + (599).to_bytes(3, "little")
    )
    assert image_dimensions(png) == (640, 480)
    assert image_dimensions(gif) == (320, 200)
    assert image_dimensions(jpeg) == (250, 100)
    assert image_dimensions(webp_x) == (800, 600)
    assert image_dimensions(b"\xff\xd8\xff\xe0\x00") is None
    assert image_dimensions(PDF) is None
    assert image_dimensions(b"") is None


def test_worker_loop_survives_database_outage_and_stops() -> None:
    settings = Settings(
        database_url=SecretStr("postgresql://invalid:invalid@127.0.0.1:1/unavailable"),
        worker_poll_seconds=0.01,
    )
    worker = Worker(settings, FileSystemStorage(Path("unused")))
    stop = threading.Event()
    thread = threading.Thread(target=worker.run_forever, args=(stop,))
    thread.start()
    stop.set()
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert str(os.getpid()) in worker.worker_id
    assert worker.worker_id != Worker(settings, FileSystemStorage(Path("unused"))).worker_id


def test_pdf_text_records_where_each_page_starts(tmp_path: Path) -> None:
    storage = FileSystemStorage(tmp_path)
    data = build_pdf("Erste Seite", "", "Dritte Seite mit Steuer")
    outcome = pdf_text(file_item(stored(storage, data), "document"), storage)
    text = outcome.updates["extracted_text"]
    assert text is not None
    starts = outcome.metadata["page_starts"]
    assert outcome.metadata["pages"] == 3 and starts == [0, 12, 13]
    pages = [text[a:b].rstrip("\n") for a, b in zip(starts, [*starts[1:], len(text)], strict=True)]
    assert pages == ["Erste Seite", "", "Dritte Seite mit Steuer"]


def test_pdf_text_truncates_at_the_byte_limit_and_marks_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import bag.processors

    monkeypatch.setattr(bag.processors, "MAX_EXTRACTED_BYTES", 20)
    storage = FileSystemStorage(tmp_path)
    data = build_pdf("Erste Seite", "Zweite Seite ist lang", "Dritte")
    outcome = pdf_text(file_item(stored(storage, data), "document"), storage)
    text = outcome.updates["extracted_text"]
    assert text is not None and len(text.encode("utf-8")) <= 20
    assert outcome.metadata["truncated"] is True
    assert outcome.metadata["page_starts"] == [0, 12]
    assert text.startswith("Erste Seite\nZweite")

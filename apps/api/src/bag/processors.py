import codecs
import io
import re
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass
from itertools import islice

import filetype
from pypdf import PasswordType, PdfReader
from pypdf.errors import PdfReadError

from bag.fetch import UrlFetcher, clean_text
from bag.imaging import (
    INPUT_MIME_TYPES,
    MAX_INPUT_BYTES,
    MAX_OUTPUT_BYTES,
    OUTPUT_MIME_TYPE,
    ImageRejected,
    render_isolated,
)
from bag.mailparse import parse_mail, searchable_text
from bag.ocr import LANGUAGES as OCR_LANGUAGES
from bag.ocr import MAX_PDF_BYTES, MIN_CHARACTERS, OcrRejected, ocr_image, ocr_pdf_page
from bag.ocr import available as ocr_available
from bag.processing import (
    MAX_EXTRACTED_BYTES,
    SKIPPED,
    Outcome,
    ProcessingItem,
    Processor,
    ProcessorError,
    SnapshotBlob,
    is_plain_text,
)
from bag.storage import BlobStorage, StorageError, UploadTooLarge

SIGNATURE_BYTES = 8192
# Re-exported for processors' callers and tests; the contract lives in bag.processing.
__all__ = [
    "MAX_EXTRACTED_BYTES",
    "PROCESSORS",
    "SKIPPED",
    "Outcome",
    "ProcessingItem",
    "Processor",
    "ProcessorError",
    "SnapshotBlob",
    "detect_language",
    "image_dimensions",
    "image_meta",
    "is_plain_text",
    "kind_for",
    "language",
    "looks_like_text",
    "mime_detect",
    "mail_text",
    "ocr",
    "pdf_text",
    "sniff_mime",
    "text_extract",
    "thumbnail",
]


def kind_for(mime_type: str) -> str:
    if mime_type.startswith("image/"):
        return "image"
    if mime_type == "application/pdf":
        return "document"
    return "file"


def looks_like_text(sample: bytes) -> bool:
    try:
        # A sample may end inside a multi-byte sequence; only invalid bytes are errors.
        decoded = codecs.getincrementaldecoder("utf-8")().decode(sample, final=False)
    except UnicodeDecodeError:
        return False
    return is_plain_text(decoded)


_HEADER_NAME = re.compile(rb"([!-9;-~]+):")
_MAIL_HEADERS = frozenset({b"subject", b"date", b"message-id", b"mime-version", b"to"})


def looks_like_mail(sample: bytes) -> bool:
    """An RFC 5322 message (.eml): a header block with From and another mail header."""
    head = re.split(rb"\r?\n\r?\n", sample, maxsplit=1)
    lines = head[0].splitlines()
    if len(head) == 1 and lines:
        # The sample may end inside a long header block; its last line can be cut off.
        lines = lines[:-1]
    names: set[bytes] = set()
    for line in lines:
        if line[:1] in (b" ", b"\t"):
            continue
        match = _HEADER_NAME.match(line)
        if match is None:
            return False
        names.add(match.group(1).lower())
    return b"from" in names and bool(names & _MAIL_HEADERS)


def sniff_mime(sample: bytes) -> str:
    mime: str | None = filetype.guess_mime(sample)
    if mime is not None:
        return mime
    if looks_like_mail(sample):
        return "message/rfc822"
    return "text/plain" if looks_like_text(sample) else "application/octet-stream"


def _read_sample(item: ProcessingItem, storage: BlobStorage) -> bytes:
    assert item.original is not None
    try:
        with storage.open_verified(item.original) as source:
            return source.read(SIGNATURE_BYTES)
    except StorageError as exc:
        raise ProcessorError("Original unavailable or failed its integrity check") from exc


def mime_detect(item: ProcessingItem, storage: BlobStorage) -> Outcome:
    if item.original is None:
        if item.kind == "text":
            return Outcome("succeeded", {"mime_type": "text/plain"})
        return SKIPPED
    mime = sniff_mime(_read_sample(item, storage))
    updates: dict[str, str | None] = {"mime_type": mime}
    if item.kind in {"file", "image", "document"}:
        updates["kind"] = kind_for(mime)
    return Outcome("succeeded", updates)


@dataclass(frozen=True)
class PlainText:
    text: str
    truncated: bool


def plain_text(item: ProcessingItem, storage: BlobStorage) -> PlainText | None:
    """The item's own text: inline content or a decoded UTF-8 text file, else None."""
    if item.original is None:
        if item.kind == "text" and item.content is not None:
            return PlainText(item.content, False)
        return None
    try:
        with storage.open_verified(item.original) as source:
            data = source.read(MAX_EXTRACTED_BYTES + 1)
    except StorageError as exc:
        raise ProcessorError("Original unavailable or failed its integrity check") from exc
    # Decide from content, not from a possibly not yet detected MIME type.
    if sniff_mime(data[:SIGNATURE_BYTES]) != "text/plain":
        return None
    truncated = len(data) > MAX_EXTRACTED_BYTES
    try:
        text = codecs.getincrementaldecoder("utf-8")().decode(
            data[:MAX_EXTRACTED_BYTES], final=not truncated
        )
    except UnicodeDecodeError:
        return None
    if not is_plain_text(text):
        return None
    return PlainText(text, truncated)


def text_extract(item: ProcessingItem, storage: BlobStorage) -> Outcome:
    found = plain_text(item, storage)
    if found is None:
        return SKIPPED
    return Outcome(
        "succeeded",
        {"extracted_text": found.text},
        {"truncated": found.truncated, "extracted_bytes": len(found.text.encode("utf-8"))},
    )


# Frequent function words that rarely overlap between the two languages.
STOPWORDS: dict[str, frozenset[str]] = {
    "de": frozenset(
        "der die das und ist nicht ein eine sich mit auch auf für von dem den des im "
        "sind wird werden wurde noch nur aber oder wenn wie aus bei nach über zu zum zur "
        "als kann ich wir ihr sie es dass sein seine ihre einem einer eines diese dieser "
        "haben hat mich dich uns euch schon sehr mehr hier dort keine kein".split()
    ),
    "en": frozenset(
        "the and is not a an with also for of in are will was still only but or if how "
        "from at after about to as can i we you they it that be his her this these have "
        "has me us already very more here there no their our its which what were been "
        "would should could into than then some any all".split()
    ),
}
WORD = re.compile(r"[^\W\d_]+")
MIN_HITS = 3
MIN_RATIO = 1.5
DETECT_CHARS = 20_000


def detect_language(text: str) -> str | None:
    """`de`, `en` or None when the evidence is thin or ambiguous."""
    words = WORD.findall(text[:DETECT_CHARS].lower())
    hits = {lang: sum(word in stopwords for word in words) for lang, stopwords in STOPWORDS.items()}
    winner, runner_up = sorted(hits, key=hits.get, reverse=True)  # type: ignore[arg-type]
    if hits[winner] < MIN_HITS or hits[winner] < MIN_RATIO * hits[runner_up]:
        return None
    return winner


def language(item: ProcessingItem, storage: BlobStorage) -> Outcome:
    marker = item.metadata.get("language")
    if isinstance(marker, dict) and marker.get("user"):
        # A user-set language is never overwritten by detection.
        return SKIPPED
    found = plain_text(item, storage)
    # Fall back to text another processor extracted (PDF, fetched page) on a rerun.
    text = found.text if found is not None else item.extracted_text
    if not text:
        return SKIPPED
    detected = detect_language(text)
    if detected is None:
        return Outcome("skipped", metadata={"detected": None})
    return Outcome("succeeded", {"language": detected}, {"detected": detected})


PDF_MAX_PAGES = 2000
# Scanned pages are recognised (OCR, ADR-0040) up to this many per PDF and this much time, so
# a job stays well inside its lease; the rest wait for a later reprocess with higher limits.
OCR_MAX_PAGES = 30
OCR_BUDGET_SECONDS = 180.0


def _has_text(text: str) -> bool:
    return sum(c.isalnum() for c in text) >= MIN_CHARACTERS


def _ocr_pages(
    data: bytes, texts: list[str], clock: Callable[[], float] = time.monotonic
) -> tuple[list[int], str | None]:
    """Fills pages without a text layer by OCR in place; (1-based OCR pages, skip reason)."""
    empty = [index for index, text in enumerate(texts) if not _has_text(text)]
    if not empty:
        return [], None
    if not ocr_available():
        return [], "unavailable"
    if len(data) > MAX_PDF_BYTES:
        return [], "too_large"
    recognised: list[int] = []
    reason = "page_limit" if len(empty) > OCR_MAX_PAGES else None
    deadline = clock() + OCR_BUDGET_SECONDS
    for index in empty[:OCR_MAX_PAGES]:
        if clock() > deadline:
            reason = "time_limit"
            break
        try:
            found = ocr_pdf_page(data, index)
        except OcrRejected as exc:
            if exc.reason == "unavailable":
                return recognised, "unavailable"
            continue
        except OSError as exc:
            raise ProcessorError("Text recognition could not start") from exc
        cleaned = clean_text(found.text) or ""
        if _has_text(cleaned):
            texts[index] = cleaned
            recognised.append(index + 1)
    return recognised, reason


def pdf_text(item: ProcessingItem, storage: BlobStorage) -> Outcome:
    """Text layer of PDF originals via pypdf, bounded like every other extraction.

    Pages without a text layer (scans) are recognised by OCR when Tesseract is installed.
    """
    if item.original is None:
        return SKIPPED
    try:
        with storage.open_verified(item.original) as source:
            if sniff_mime(source.read(SIGNATURE_BYTES)) != "application/pdf":
                return SKIPPED
            source.seek(0)
            try:
                reader = PdfReader(source)
                if reader.is_encrypted and reader.decrypt("") == PasswordType.NOT_DECRYPTED:
                    return Outcome("skipped", metadata={"encrypted": True})
                pages = len(reader.pages)
                texts = [
                    clean_text(page.extract_text() or "") or ""
                    for page in islice(reader.pages, PDF_MAX_PAGES)
                ]
            except (PdfReadError, ValueError, KeyError, TypeError, RecursionError) as exc:
                raise ProcessorError("PDF could not be parsed", retryable=False) from exc
            data = b""
            if not all(_has_text(text) for text in texts) and item.original.size_bytes <= (
                MAX_PDF_BYTES
            ):
                source.seek(0)
                data = source.read(MAX_PDF_BYTES + 1)
    except StorageError as exc:
        raise ProcessorError("Original unavailable or failed its integrity check") from exc
    ocr_pages, ocr_skipped = _ocr_pages(data, texts) if data else ([], None)
    if not data and not all(_has_text(text) for text in texts):
        ocr_skipped = "too_large"
    # Each page is cleaned on its own and the pages joined by one newline, so page_starts
    # (character offsets into the text) locate every page exactly and a search hit can name
    # its page (ADR-0039). The total stays within MAX_EXTRACTED_BYTES.
    kept: list[str] = []
    starts: list[int] = []
    position = 0
    budget = MAX_EXTRACTED_BYTES
    truncated = pages > PDF_MAX_PAGES
    for text in texts:
        if budget <= 0:
            truncated = True
            break
        if len(text.encode("utf-8")) > budget:
            text = clean_text(text, limit=budget) or ""
            truncated = True
        starts.append(position)
        kept.append(text)
        position += len(text) + 1
        budget -= len(text.encode("utf-8")) + 1
    metadata: dict[str, object] = {"pages": pages}
    if ocr_pages:
        metadata["ocr_pages"] = [page for page in ocr_pages if page <= len(kept)]
    if ocr_skipped:
        metadata["ocr_skipped"] = ocr_skipped
    if not any(kept):
        return Outcome("skipped", metadata={**metadata, "text_layer": False})
    text = "\n".join(kept)
    return Outcome(
        "succeeded",
        {"extracted_text": text},
        {
            **metadata,
            "truncated": truncated,
            "extracted_bytes": len(text.encode("utf-8")),
            "page_starts": starts,
        },
    )


def image_dimensions(data: bytes) -> tuple[int, int] | None:
    """Width and height from the header of PNG, GIF, JPEG or WebP data, else None."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return struct.unpack("<HH", data[6:10])
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        chunk = data[12:16]
        if chunk == b"VP8X":
            width = int.from_bytes(data[24:27], "little") + 1
            height = int.from_bytes(data[27:30], "little") + 1
            return width, height
        if chunk == b"VP8L" and len(data) >= 25:
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if chunk == b"VP8 " and len(data) >= 30:
            width, height = struct.unpack("<HH", data[26:30])
            return width & 0x3FFF, height & 0x3FFF
    if data[:2] == b"\xff\xd8":
        offset = 2
        while offset + 9 < len(data):
            if data[offset] != 0xFF:
                return None
            marker = data[offset + 1]
            if marker in {0xD8, 0x01} or 0xD0 <= marker <= 0xD7:
                offset += 2
                continue
            length = struct.unpack(">H", data[offset + 2 : offset + 4])[0]
            if marker in {
                0xC0,
                0xC1,
                0xC2,
                0xC3,
                0xC5,
                0xC6,
                0xC7,
                0xC9,
                0xCA,
                0xCB,
                0xCD,
                0xCE,
                0xCF,
            }:
                height, width = struct.unpack(">HH", data[offset + 5 : offset + 9])
                return width, height
            offset += 2 + length
    return None


IMAGE_HEADER_BYTES = 64 * 1024


def image_meta(item: ProcessingItem, storage: BlobStorage) -> Outcome:
    if item.original is None:
        return SKIPPED
    try:
        with storage.open_verified(item.original) as source:
            data = source.read(IMAGE_HEADER_BYTES)
    except StorageError as exc:
        raise ProcessorError("Original unavailable or failed its integrity check") from exc
    if not sniff_mime(data[:SIGNATURE_BYTES]).startswith("image/"):
        return SKIPPED
    dimensions = image_dimensions(data)
    if dimensions is None or min(dimensions) <= 0:
        return Outcome("skipped", metadata={"dimensions": None})
    width, height = dimensions
    return Outcome("succeeded", metadata={"width": width, "height": height})


def thumbnail(item: ProcessingItem, storage: BlobStorage) -> Outcome:
    """A bounded, re-encoded preview of a PNG, JPEG, WebP or GIF original (ADR-0023).

    Unsupported formats and images over a limit are skipped with a reason; a corrupt
    image fails permanently. The original is never changed and never served for this.
    """
    if item.original is None:
        return SKIPPED
    try:
        with storage.open_verified(item.original) as source:
            mime = sniff_mime(source.read(SIGNATURE_BYTES))
            if not mime.startswith("image/"):
                return SKIPPED
            if mime not in INPUT_MIME_TYPES:
                return Outcome("skipped", metadata={"reason": "unsupported_format"})
            if item.original.size_bytes > MAX_INPUT_BYTES:
                return Outcome("skipped", metadata={"reason": "too_large"})
            source.seek(0)
            data = source.read(MAX_INPUT_BYTES + 1)
    except StorageError as exc:
        raise ProcessorError("Original unavailable or failed its integrity check") from exc
    try:
        rendered = render_isolated(data)
    except ImageRejected as exc:
        if exc.reason == "corrupt":
            raise ProcessorError("Image could not be decoded safely", retryable=False) from exc
        return Outcome("skipped", metadata={"reason": exc.reason})
    except OSError as exc:
        raise ProcessorError("Thumbnail renderer could not start") from exc
    try:
        stored = storage.put(io.BytesIO(rendered), MAX_OUTPUT_BYTES)
    except UploadTooLarge as exc:
        raise ProcessorError("Thumbnail exceeds the size limit", retryable=False) from exc
    except StorageError as exc:
        raise ProcessorError("Thumbnail storage unavailable") from exc
    dimensions = image_dimensions(rendered)
    width, height = dimensions if dimensions is not None else (None, None)
    return Outcome(
        "succeeded",
        metadata={"width": width, "height": height, "size_bytes": len(rendered)},
        blobs=[SnapshotBlob("thumbnail", stored, OUTPUT_MIME_TYPE)],
    )


def ocr(item: ProcessingItem, storage: BlobStorage) -> Outcome:
    """Text in PNG, JPEG, WebP and GIF originals by local Tesseract (ADR-0040).

    The recognised text becomes the item's extracted text, marked by this run's metadata
    (`ocr`); the original is never changed. Undecodable and oversized images are skipped
    with a reason: the thumbnail run already reports them.
    """
    if item.original is None:
        return SKIPPED
    try:
        with storage.open_verified(item.original) as source:
            mime = sniff_mime(source.read(SIGNATURE_BYTES))
            if mime not in INPUT_MIME_TYPES:
                return SKIPPED
            if item.original.size_bytes > MAX_INPUT_BYTES:
                return Outcome("skipped", metadata={"reason": "too_large"})
            source.seek(0)
            data = source.read(MAX_INPUT_BYTES + 1)
    except StorageError as exc:
        raise ProcessorError("Original unavailable or failed its integrity check") from exc
    if not ocr_available():
        return Outcome("skipped", metadata={"reason": "unavailable"})
    try:
        found = ocr_image(data)
    except OcrRejected as exc:
        return Outcome("skipped", metadata={"reason": exc.reason})
    except OSError as exc:
        raise ProcessorError("Text recognition could not start") from exc
    text = clean_text(found.text)
    details: dict[str, object] = {"engine": "tesseract", "languages": OCR_LANGUAGES}
    if text is None or not _has_text(text):
        return Outcome("skipped", metadata={**details, "text": False})
    updates: dict[str, str | None] = {"extracted_text": text}
    marker = item.metadata.get("language")
    # The language run comes first and found no text in an image; detect it here instead,
    # unless the user set the language.
    detected = None if isinstance(marker, dict) and marker.get("user") else detect_language(text)
    if detected is not None:
        updates["language"] = detected
    return Outcome(
        "succeeded",
        updates,
        {
            **details,
            "language": detected,
            "words": found.words,
            "confidence": found.confidence,
            "extracted_bytes": len(text.encode("utf-8")),
        },
    )


MAX_MAIL_BYTES = 64 * 1024 * 1024


def mail_text(item: ProcessingItem, storage: BlobStorage) -> Outcome:
    """Stored e-mails (.eml, ADR-0044): sender, subject and body become searchable text.

    The subject is the default title; an HTML body is kept as a derived `snapshot`, shown
    only in the sandboxed preview. Attachments became items of their own at capture.
    """
    if item.original is None:
        return SKIPPED
    try:
        with storage.open_verified(item.original) as source:
            if sniff_mime(source.read(SIGNATURE_BYTES)) != "message/rfc822":
                return SKIPPED
            if item.original.size_bytes > MAX_MAIL_BYTES:
                return Outcome("skipped", metadata={"reason": "too_large"})
            source.seek(0)
            data = source.read(MAX_MAIL_BYTES + 1)
    except StorageError as exc:
        raise ProcessorError("Original unavailable or failed its integrity check") from exc
    try:
        mail = parse_mail(data)
    except ValueError as exc:
        raise ProcessorError("Mail could not be parsed", retryable=False) from exc
    text = clean_text(searchable_text(mail))
    updates: dict[str, str | None] = {"extracted_text": text}
    marker = item.metadata.get("language")
    user_language = isinstance(marker, dict) and marker.get("user")
    detected = detect_language(mail.text) if mail.text and not user_language else None
    if detected is not None:
        updates["language"] = detected
    blobs = []
    if mail.html:
        try:
            snapshot = storage.put(io.BytesIO(mail.html.encode("utf-8")), MAX_MAIL_BYTES)
        except (UploadTooLarge, StorageError) as exc:
            raise ProcessorError("Mail view could not be stored") from exc
        blobs.append(SnapshotBlob("snapshot", snapshot, "text/html"))
    return Outcome(
        "succeeded",
        updates,
        {
            "sender": mail.sender,
            "sender_name": mail.sender_name,
            "recipients": mail.recipients,
            "subject": mail.subject,
            "date": mail.date.isoformat() if mail.date else None,
            "attachments": [a.filename for a in mail.attachments][:50],
            "html": bool(mail.html),
            "language": detected,
            "extracted_bytes": len((text or "").encode("utf-8")),
        },
        defaults={"title": mail.subject[:500]} if mail.subject else {},
        provenance={"title": "mail:subject"} if mail.subject else {},
        blobs=blobs,
    )


PROCESSORS: dict[str, Processor] = {
    "mime_detect": mime_detect,
    "text_extract": text_extract,
    "language": language,
    "url_fetch": UrlFetcher(),
    "image_meta": image_meta,
    "pdf_text": pdf_text,
    "thumbnail": thumbnail,
    "ocr": ocr,
    "mail_text": mail_text,
}

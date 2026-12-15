"""Local text recognition for images and scanned PDF pages: ADR-0040, vision P-04."""

import io
from itertools import count

import pytest
from bag import imaging, ocr, processors
from bag.config import Settings
from bag.db import connection
from bag.ocr import OcrRejected, Recognised
from bag.processing import ProcessorError
from bag.storage import FileSystemStorage
from bag.worker import Worker
from fastapi.testclient import TestClient
from helpers import build_pdf, drain, runs
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from test_search_fields import found, upload

needs_tesseract = pytest.mark.skipif(not ocr.available(), reason="tesseract is not installed")

RECEIPT = ("Kassenbon Baumarkt", "Schrauben 4711")


def scan(*lines: str, size: tuple[int, int] = (900, 300)) -> Image.Image:
    """A clean 'scan': black text on white, as a phone or a scanner would deliver it."""
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=36)
    for row, line in enumerate(lines):
        draw.text((40, 40 + row * 70), line, fill="black", font=font)
    return image


def png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def scanned_pdf(*pages: Image.Image) -> bytes:
    buffer = io.BytesIO()
    pages[0].save(buffer, "PDF", resolution=150, save_all=True, append_images=list(pages[1:]))
    return buffer.getvalue()


def mixed_pdf() -> bytes:
    """Page 1 has a text layer, page 2 is a scan, page 3 has a text layer again."""
    writer = PdfWriter()
    texts = PdfReader(io.BytesIO(build_pdf("Deckblatt Antrag", "Anlage Ende")))
    scanned = PdfReader(io.BytesIO(scanned_pdf(scan("Mietvertrag Wohnung"))))
    writer.add_page(texts.pages[0])
    writer.add_page(scanned.pages[0])
    writer.add_page(texts.pages[1])
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def metadata(settings: Settings, item_id: str) -> dict[str, object]:
    with connection(settings) as conn:
        row = conn.execute("SELECT metadata FROM item WHERE id = %s", (item_id,)).fetchone()
    assert row is not None
    value: dict[str, object] = row["metadata"]
    return value


def item_text(settings: Settings, item_id: str) -> tuple[str | None, str | None]:
    with connection(settings) as conn:
        row = conn.execute(
            "SELECT extracted_text, language FROM item WHERE id = %s", (item_id,)
        ).fetchone()
    assert row is not None
    return row["extracted_text"], row["language"]


# Pure functions -------------------------------------------------------------------------------

HEADER = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
)


def tsv(*rows: tuple[int, int, int, int, float, str]) -> str:
    lines = [HEADER]
    for level, block, par, line, conf, word in rows:
        lines.append(f"{level}\t1\t{block}\t{par}\t{line}\t1\t0\t0\t10\t10\t{conf}\t{word}")
    return "\n".join(lines)


def test_only_confident_words_are_kept_line_by_line() -> None:
    found = ocr._words(
        tsv(
            (4, 1, 1, 1, -1, ""),
            (5, 1, 1, 1, 96.0, "Rechnung"),
            (5, 1, 1, 1, 90.0, "4711"),
            (5, 1, 1, 2, 12.0, "~@#"),
            (5, 2, 1, 1, 80.0, "Wohnung"),
            (5, 2, 1, 1, 70.0, " "),
        )
    )
    assert found.text == "Rechnung 4711\nWohnung"
    assert found.words == 3
    assert found.confidence == 88.7


def test_too_little_text_counts_as_none() -> None:
    assert ocr._words(tsv((5, 1, 1, 1, 95.0, "a"), (5, 1, 1, 1, 95.0, "|"))) == Recognised(
        "", 0, 0.0
    )
    assert ocr._words("") == Recognised("", 0, 0.0)
    assert ocr._words(tsv((5, 1, 1, 1, 95.0, "x")) + "\nbroken\trow").text == ""


def test_the_child_rejects_oversized_input_before_spawning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def spawn(args: list[str], data: bytes) -> Recognised:
        raise AssertionError("no child for oversized input")

    monkeypatch.setattr(ocr, "_spawn", spawn)
    with pytest.raises(OcrRejected) as image:
        ocr.ocr_image(b"\0" * (imaging.MAX_INPUT_BYTES + 1))
    with pytest.raises(OcrRejected) as pdf:
        ocr.ocr_pdf_page(b"\0" * (ocr.MAX_PDF_BYTES + 1), 0)
    assert image.value.reason == pdf.value.reason == "too_large"


def fake_pages(
    monkeypatch: pytest.MonkeyPatch, outcome: dict[int, Recognised | OcrRejected]
) -> list[int]:
    calls: list[int] = []

    def page(data: bytes, index: int) -> Recognised:
        calls.append(index)
        result = outcome.get(index, Recognised(f"Seite {index + 1} erkannt", 3, 90.0))
        if isinstance(result, OcrRejected):
            raise result
        return result

    monkeypatch.setattr(processors, "ocr_available", lambda: True)
    monkeypatch.setattr(processors, "ocr_pdf_page", page)
    return calls


def test_only_pages_without_text_are_recognised(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = fake_pages(monkeypatch, {2: OcrRejected("corrupt"), 3: Recognised("..", 0, 0.0)})
    texts = ["Deckblatt", "", "  ", "", "Ende"]
    assert processors._ocr_pages(b"%PDF", texts) == ([2], None)
    assert calls == [1, 2, 3]
    # A page that failed or yielded nothing stays empty; the others are untouched.
    assert texts == ["Deckblatt", "Seite 2 erkannt", "  ", "", "Ende"]
    assert processors._ocr_pages(b"%PDF", ["Alles", "vorhanden"]) == ([], None)


def test_page_and_time_limits_leave_the_rest_for_later(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = fake_pages(monkeypatch, {})
    monkeypatch.setattr(processors, "OCR_MAX_PAGES", 2)
    texts = ["", "", "", ""]
    assert processors._ocr_pages(b"%PDF", texts) == ([1, 2], "page_limit")
    assert texts[2:] == ["", ""]

    calls.clear()
    monkeypatch.setattr(processors, "OCR_MAX_PAGES", 30)
    ticks = count(step=processors.OCR_BUDGET_SECONDS / 2 + 1)
    pages, reason = processors._ocr_pages(b"%PDF", [""] * 5, clock=lambda: float(next(ticks)))
    assert (pages, reason) == ([1], "time_limit")
    assert calls == [0]


def test_missing_tesseract_or_a_start_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(processors, "ocr_available", lambda: False)
    assert processors._ocr_pages(b"%PDF", [""]) == ([], "unavailable")

    fake_pages(monkeypatch, {1: OcrRejected("unavailable")})
    assert processors._ocr_pages(b"%PDF", ["", "", ""]) == ([1], "unavailable")

    def broken(data: bytes, index: int) -> Recognised:
        raise OSError("fork failed")

    monkeypatch.setattr(processors, "ocr_pdf_page", broken)
    with pytest.raises(ProcessorError) as exc:
        processors._ocr_pages(b"%PDF", [""])
    assert exc.value.retryable


# The real engine ------------------------------------------------------------------------------


@needs_tesseract
def test_the_child_recognises_an_image_and_rejects_garbage() -> None:
    found = ocr.ocr_image(png(scan(*RECEIPT)))
    assert "Kassenbon" in found.text and "4711" in found.text
    assert found.words >= 4 and found.confidence >= ocr.MIN_CONFIDENCE
    with pytest.raises(OcrRejected) as exc:
        ocr.ocr_image(b"\x89PNG\r\n\x1a\nnot really")
    assert exc.value.reason == "corrupt"
    blank = ocr.ocr_image(png(Image.new("RGB", (400, 300), "white")))
    assert blank == Recognised("", 0, 0.0)
    with pytest.raises(OcrRejected) as page:
        ocr.ocr_pdf_page(scanned_pdf(scan("Eins")), 5)
    assert page.value.reason == "corrupt"


@needs_tesseract
@pytest.mark.integration
def test_a_photographed_receipt_becomes_findable(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    item = upload(client, headers, "IMG_2041.png", png(scan(*RECEIPT)))
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))

    assert runs(client, headers, item)["ocr"]["status"] == "succeeded"
    assert found(client, headers, "kassenbon") == [item]
    assert found(client, headers, "4711") == [item]
    text, language = item_text(settings, item)
    assert text is not None and "Schrauben" in text
    marker = metadata(settings, item)["ocr"]
    assert isinstance(marker, dict)
    assert marker["engine"] == "tesseract" and marker["languages"] == "deu+eng"
    assert marker["words"] >= 4 and marker["confidence"] >= ocr.MIN_CONFIDENCE
    assert marker["language"] == language
    detail = client.get(f"/api/v1/items/{item}", headers=headers).json()
    assert "Kassenbon" in detail["extracted_text"]
    assert detail["recognised"]["pages"] is None
    assert detail["recognised"]["confidence"] == marker["confidence"]


@needs_tesseract
@pytest.mark.integration
def test_images_without_text_stay_unsearchable(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    item = upload(client, headers, "himmel.png", png(Image.new("RGB", (800, 600), (90, 140, 220))))
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))
    run = runs(client, headers, item)["ocr"]
    assert run["status"] == "skipped"
    assert metadata(settings, item)["ocr"] == {
        "engine": "tesseract",
        "languages": "deu+eng",
        "text": False,
    }
    assert item_text(settings, item) == (None, None)


@needs_tesseract
@pytest.mark.integration
def test_a_scanned_pdf_is_recognised_page_by_page(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    scanned = upload(
        client,
        headers,
        "scan.pdf",
        scanned_pdf(scan("Steuerbescheid Finanzamt"), scan("Einspruch Frist")),
    )
    mixed = upload(client, headers, "antrag.pdf", mixed_pdf())
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))

    info = metadata(settings, scanned)["pdf_text"]
    assert isinstance(info, dict)
    assert info["pages"] == 2 and info["ocr_pages"] == [1, 2]
    assert "ocr_skipped" not in info
    assert found(client, headers, "finanzamt") == [scanned]
    rows = client.get("/api/v1/search", params={"q": "einspruch"}, headers=headers).json()
    assert [(row["id"], row["page"]) for row in rows["results"]] == [(scanned, 2)]

    mixed_info = metadata(settings, mixed)["pdf_text"]
    assert isinstance(mixed_info, dict)
    assert mixed_info["pages"] == 3 and mixed_info["ocr_pages"] == [2]
    hits = client.get("/api/v1/search", params={"q": "mietvertrag"}, headers=headers).json()
    assert [(row["id"], row["page"]) for row in hits["results"]] == [(mixed, 2)]
    page = client.get(f"/api/v1/items/{mixed}/pages/2", headers=headers).json()
    assert "Mietvertrag" in page["text"]
    detail = client.get(f"/api/v1/items/{mixed}", headers=headers).json()
    assert detail["recognised"] == {"pages": [2], "confidence": None}
    assert client.get(f"/api/v1/items/{scanned}", headers=headers).json()["recognised"] == {
        "pages": [1, 2],
        "confidence": None,
    }
    assert client.get(f"/api/v1/items/{mixed}/pages/3", headers=headers).json()["text"] == (
        "Anlage Ende"
    )


@pytest.mark.integration
def test_without_tesseract_scans_and_images_are_skipped_with_a_reason(
    settings: Settings,
    client: TestClient,
    headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(processors, "ocr_available", lambda: False)
    image = upload(client, headers, "zettel.png", png(scan("Zettel")))
    pdf = upload(client, headers, "scan.pdf", scanned_pdf(scan("Zettel")))
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))

    assert metadata(settings, image)["ocr"] == {"reason": "unavailable"}
    info = metadata(settings, pdf)["pdf_text"]
    assert info == {"pages": 1, "ocr_skipped": "unavailable", "text_layer": False}
    assert runs(client, headers, pdf)["pdf_text"]["status"] == "skipped"

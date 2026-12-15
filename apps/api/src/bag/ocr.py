"""Text recognition (OCR) for images and scanned PDF pages (ADR-0040).

Tesseract runs locally with German and English data. Untrusted input is decoded (Pillow for
images, PDFium for PDF pages) and recognised only in a child Python process with address
space, CPU and wall-clock limits, like thumbnails (ADR-0023); Tesseract itself runs as that
child's own child and inherits the limits. The worker only ever sees plain text.
"""

import io
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Final

from PIL import Image, ImageOps, UnidentifiedImageError

from bag.imaging import INPUT_FORMATS, MAX_DIMENSION, MAX_INPUT_BYTES, MAX_PIXELS

LANGUAGES: Final = "deu+eng"
# Words Tesseract is less sure of than this are dropped: photos without text otherwise yield
# a few random "words" that would make them findable by nonsense.
MIN_CONFIDENCE: Final = 60
# A result with fewer letters or digits than this counts as "no text".
MIN_CHARACTERS: Final = 3
# Small images are scaled up before recognition; Tesseract wants letters ~30 px high.
UPSCALE_BELOW: Final = 1200
# PDF pages are rendered at this resolution, and at most this large.
RENDER_DPI: Final = 200
MAX_PAGE_PIXELS: Final = 40_000_000
MAX_PDF_BYTES: Final = 64 * 1024 * 1024
MAX_OUTPUT_BYTES: Final = 1024 * 1024

CHILD_MEMORY_BYTES: Final = 1024 * 1024 * 1024
CHILD_CPU_SECONDS: Final = 60
CHILD_WALL_SECONDS: Final = 90

EXIT_CORRUPT: Final = 11
EXIT_TOO_LARGE: Final = 12
EXIT_UNAVAILABLE: Final = 14
_REASONS: Final = {
    EXIT_CORRUPT: "corrupt",
    EXIT_TOO_LARGE: "too_large",
    EXIT_UNAVAILABLE: "unavailable",
}
# Where the child looks for the tesseract binary; it runs without the worker's environment.
_SEARCH_PATH: Final = "/usr/bin:/usr/local/bin:/opt/homebrew/bin"


class OcrRejected(Exception):
    """Recognition did not run or failed; `reason` is a stable token.

    `corrupt`: the input does not decode, or the decoder or Tesseract crashed or hung;
    `too_large`: over a byte, pixel or memory limit; `unavailable`: no Tesseract installed.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Recognised:
    text: str
    words: int
    # Mean confidence (0–100) of the kept words.
    confidence: float


def available() -> bool:
    return shutil.which("tesseract", path=_SEARCH_PATH) is not None


def _words(tsv: str) -> Recognised:
    """Lines of the confident words of Tesseract's TSV output, blocks separated by a newline."""
    lines: dict[tuple[str, str, str], list[str]] = {}
    scores: list[float] = []
    for row in tsv.splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) != 12 or cells[0] != "5" or not cells[11].strip():
            continue
        try:
            confidence = float(cells[10])
        except ValueError:
            continue
        if confidence < MIN_CONFIDENCE:
            continue
        lines.setdefault((cells[2], cells[3], cells[4]), []).append(cells[11].strip())
        scores.append(confidence)
    text = "\n".join(" ".join(words) for words in lines.values())
    if sum(c.isalnum() for c in text) < MIN_CHARACTERS:
        return Recognised("", 0, 0.0)
    return Recognised(text, len(scores), round(sum(scores) / len(scores), 1))


def _tesseract(image: Image.Image) -> Recognised:
    binary = shutil.which("tesseract", path=_SEARCH_PATH)
    if binary is None:
        raise OcrRejected("unavailable")
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    done = subprocess.run(  # noqa: S603 - fixed argv, no shell; the image goes in on stdin
        [binary, "stdin", "stdout", "-l", LANGUAGES, "--psm", "3", "tsv"],
        input=buffer.getvalue(),
        capture_output=True,
        # One thread keeps memory within the inherited limit and the CPU time predictable.
        env={"OMP_THREAD_LIMIT": "1"},
        timeout=CHILD_WALL_SECONDS,
        check=False,
    )
    if done.returncode != 0:
        raise OcrRejected("corrupt")
    return _words(done.stdout.decode("utf-8", errors="replace"))


def _prepared(image: Image.Image) -> Image.Image:
    """Grayscale, upright, and large enough for Tesseract."""
    try:
        image = ImageOps.exif_transpose(image)
    except Exception:  # noqa: BLE001 - malformed EXIF is untrusted metadata, not fatal
        pass
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        # Text on a transparent background (screenshots) reads as black on white.
        background = Image.new("RGBA", image.size, "white")
        image = Image.alpha_composite(background, image.convert("RGBA"))
    image = image.convert("L")
    edge = max(image.size)
    if edge < UPSCALE_BELOW:
        factor = min(3.0, UPSCALE_BELOW / edge)
        size = (round(image.width * factor), round(image.height * factor))
        image = image.resize(size, Image.Resampling.LANCZOS)
    return image


def recognise_image(data: bytes) -> Recognised:
    """Text of a PNG, JPEG, WebP or GIF (first frame). Call only in the limited child."""
    if len(data) > MAX_INPUT_BYTES:
        raise OcrRejected("too_large")
    try:
        with Image.open(io.BytesIO(data), formats=INPUT_FORMATS) as source:
            width, height = source.size
            if width <= 0 or height <= 0:
                raise OcrRejected("corrupt")
            if max(width, height) > MAX_DIMENSION or width * height > MAX_PIXELS:
                raise OcrRejected("too_large")
            source.load()
            return _tesseract(_prepared(source))
    except OcrRejected:
        raise
    except (Image.DecompressionBombError, MemoryError) as exc:
        raise OcrRejected("too_large") from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError) as exc:
        raise OcrRejected("corrupt") from exc


def recognise_pdf_page(data: bytes, index: int) -> Recognised:
    """Text of page `index` (from 0) of a PDF, rendered with PDFium. Call only in the child."""
    import pypdfium2

    if len(data) > MAX_PDF_BYTES:
        raise OcrRejected("too_large")
    try:
        document = pypdfium2.PdfDocument(data)
        try:
            if not 0 <= index < len(document):
                raise OcrRejected("corrupt")
            page = document[index]
            width, height = page.get_size()
            scale = RENDER_DPI / 72
            if width <= 0 or height <= 0:
                raise OcrRejected("corrupt")
            if width * height * scale * scale > MAX_PAGE_PIXELS:
                # Huge pages (posters, plans) are rendered smaller instead of refused.
                scale = (MAX_PAGE_PIXELS / (width * height)) ** 0.5
            image = page.render(scale=scale, grayscale=True).to_pil()
            return _tesseract(_prepared(image))
        finally:
            document.close()
    except OcrRejected:
        raise
    except MemoryError as exc:
        raise OcrRejected("too_large") from exc
    except (pypdfium2.PdfiumError, OSError, ValueError) as exc:
        raise OcrRejected("corrupt") from exc


def _limit_resources() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (CHILD_MEMORY_BYTES, CHILD_MEMORY_BYTES))
        resource.setrlimit(resource.RLIMIT_CPU, (CHILD_CPU_SECONDS, CHILD_CPU_SECONDS))
        resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ImportError, ValueError, OSError):
        # Platforms without these limits (macOS development) keep the wall-clock bound.
        pass


def main(argv: list[str] | None = None) -> int:
    """Child entry point: `image` or `pdf <index>`; input on stdin, result on stdout.

    The result is the mean confidence, the word count and the text, one per line.
    """
    args = sys.argv[1:] if argv is None else argv
    _limit_resources()
    data = sys.stdin.buffer.read(max(MAX_INPUT_BYTES, MAX_PDF_BYTES) + 1)
    try:
        if args == ["image"]:
            found = recognise_image(data)
        elif len(args) == 2 and args[0] == "pdf" and args[1].isdigit():
            found = recognise_pdf_page(data, int(args[1]))
        else:
            return 2
    except OcrRejected as exc:
        return {reason: code for code, reason in _REASONS.items()}[exc.reason]
    except MemoryError:
        return EXIT_TOO_LARGE
    except subprocess.TimeoutExpired:
        return EXIT_CORRUPT
    payload = f"{found.confidence}\n{found.words}\n{found.text}".encode()
    sys.stdout.buffer.write(payload[:MAX_OUTPUT_BYTES])
    sys.stdout.buffer.flush()
    return 0


def _spawn(args: list[str], data: bytes) -> Recognised:
    """Run `python -m bag.ocr` with limits. Raises `OcrRejected`, or `OSError` when the
    child cannot be started (a retryable condition)."""
    with tempfile.TemporaryFile() as output:
        try:
            done = subprocess.run(  # noqa: S603 - fixed argv, no shell, no user data in argv
                [sys.executable, "-I", "-m", "bag.ocr", *args],
                input=data,
                stdout=output,
                stderr=subprocess.DEVNULL,
                # The child never needs the database URL or any other secret.
                env={},
                timeout=CHILD_WALL_SECONDS + 10,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise OcrRejected("corrupt") from exc
        if done.returncode in _REASONS:
            raise OcrRejected(_REASONS[done.returncode])
        if done.returncode != 0:
            # A signal (decoder crash, CPU limit) or an unexpected exception.
            raise OcrRejected("corrupt")
        output.seek(0)
        raw = output.read(MAX_OUTPUT_BYTES + 1).decode("utf-8", errors="replace")
    confidence, words, text = (raw.split("\n", 2) + ["", "", ""])[:3]
    try:
        return Recognised(text, int(words), float(confidence))
    except ValueError as exc:
        raise OcrRejected("corrupt") from exc


def ocr_image(data: bytes) -> Recognised:
    if len(data) > MAX_INPUT_BYTES:
        raise OcrRejected("too_large")
    return _spawn(["image"], data)


def ocr_pdf_page(data: bytes, index: int) -> Recognised:
    if len(data) > MAX_PDF_BYTES:
        raise OcrRejected("too_large")
    return _spawn(["pdf", str(index)], data)


if __name__ == "__main__":
    sys.exit(main())

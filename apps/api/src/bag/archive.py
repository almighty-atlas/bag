"""Self-contained page archives (vision P-01, ADR-0043).

From the HTML that `url_fetch` already fetched, one standalone HTML file is built: images,
stylesheets and fonts are fetched through the same SSRF-guarded `UrlFetcher` (every
address and redirect checked, size and time bounded), checked by their bytes and inlined
as `data:` URIs; scripts, frames, plugins, event handlers and other active content are
dropped, and a Content-Security-Policy that allows nothing but inline styles and `data:`
images and fonts is put first into the head. The archive is stored as a derived blob
(`archive`), served only as an attachment and shown only in the sandboxed preview.
"""

import base64
import html
import ipaddress
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Final, Literal
from urllib.parse import urljoin, urlsplit

from bag.fetch import Blocked, UrlFetcher
from bag.processing import ProcessorError

Scope = Literal["off", "same-site", "all"]

POLICY: Final = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; "
    "form-action 'none'; base-uri 'none'"
)
BUDGET_SECONDS: Final = 60.0
MAX_CSS_DEPTH: Final = 3

# Removed together with everything inside them.
DROP_WITH_CONTENT: Final = frozenset(
    {
        "script", "iframe", "frame", "frameset", "object", "applet", "template", "noembed",
        "video", "audio", "canvas", "portal", "fencedframe", "dialog",
        # SVG animation can set attributes such as href after the fact.
        "set", "animate", "animatemotion", "animatetransform", "discard",
    }
)  # fmt: skip
# Removed, content kept (or void elements).
DROP_TAG: Final = frozenset({"embed", "base", "source", "track", "param", "slot"})
VOID: Final = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
     "source", "track", "wbr"}
)  # fmt: skip
URL_ATTRIBUTES: Final = frozenset({"href", "src", "action", "formaction", "xlink:href", "poster"})
DROP_ATTRIBUTES: Final = frozenset(
    {"srcdoc", "srcset", "sizes", "ping", "integrity", "nonce", "crossorigin", "formaction",
     "action", "poster", "background", "lowsrc", "dynsrc", "manifest", "codebase", "archive",
     "data-src", "data-srcset", "data-lazy-src", "data-original", "is", "popovertarget"}
)  # fmt: skip
SAFE_SCHEMES: Final = frozenset({"http", "https", "mailto", "tel"})
TINY_PLACEHOLDER: Final = 512

_CSS_URL = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^)'"\s]*))\s*\)""", re.I)
_CSS_IMPORT = re.compile(
    r"""@import\s+(?:url\(\s*)?(?:"([^"]*)"|'([^']*)'|([^)'"\s;]+))\s*\)?\s*([^;]*);""", re.I
)


def sniff(data: bytes) -> str | None:
    """The image or font type of `data` by its bytes; None for anything else."""
    head = data[:64]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[4:12] in (b"ftypavif", b"ftypavis"):
        return "image/avif"
    if head[:4] == b"\x00\x00\x01\x00":
        return "image/x-icon"
    if head[:4] == b"wOF2":
        return "font/woff2"
    if head[:4] == b"wOFF":
        return "font/woff"
    if head[:4] in (b"\x00\x01\x00\x00", b"true"):
        return "font/ttf"
    if head[:4] == b"OTTO":
        return "font/otf"
    text = data[:2048].lstrip().lower()
    if (text.startswith(b"<svg") or text.startswith(b"<?xml")) and b"<svg" in text:
        return "image/svg+xml"
    return None


def site(host: str) -> str:
    """A rough registrable domain: two labels, three under `co.uk`-style suffixes."""
    host = host.lower().rstrip(".")
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        pass
    else:
        return host
    labels = host.split(".")
    second_level = {"co", "com", "net", "org", "gov", "ac", "edu", "ne", "or", "go", "gv"}
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in second_level:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


@dataclass
class Archiver:
    fetcher: UrlFetcher
    page_url: str
    scope: Scope = "same-site"
    max_resources: int = 80
    max_bytes: int = 20 * 1024 * 1024
    clock: Callable[[], float] = time.monotonic
    budget_seconds: float = BUDGET_SECONDS
    fetched: int = 0
    total_bytes: int = 0
    failed: int = 0
    foreign: int = 0
    over_limit: int = 0
    cache: dict[str, str | None] = field(default_factory=dict)
    deadline: float = 0.0

    def __post_init__(self) -> None:
        self.deadline = self.clock() + self.budget_seconds
        self.site = site(urlsplit(self.page_url).hostname or "")

    def stats(self) -> dict[str, int]:
        return {
            "resources": self.fetched,
            "resource_bytes": self.total_bytes,
            "failed": self.failed,
            "foreign": self.foreign,
            "over_limit": self.over_limit,
        }

    def _allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            return False
        if self.scope == "all":
            return True
        return site(parts.hostname) == self.site

    def _get(self, url: str) -> tuple[bytes, str, str | None] | None:
        """Fetch one resource within the limits; None when it is not taken."""
        if not self._allowed(url):
            self.foreign += 1
            return None
        if (
            self.fetched >= self.max_resources
            or self.total_bytes >= self.max_bytes
            or self.clock() > self.deadline
        ):
            self.over_limit += 1
            return None
        self.fetched += 1
        try:
            result = self.fetcher.fetch(url)
        except (Blocked, ProcessorError):
            self.failed += 1
            return None
        if self.total_bytes + len(result.body) > self.max_bytes:
            self.over_limit += 1
            return None
        self.total_bytes += len(result.body)
        return result.body, result.mime_type, result.charset

    def data_uri(self, url: str) -> str | None:
        """An image or font as a `data:` URI, by its sniffed type."""
        if url in self.cache:
            return self.cache[url]
        found = self._get(url)
        value = None
        if found is not None:
            kind = sniff(found[0])
            if kind is None:
                self.failed += 1
            else:
                value = f"data:{kind};base64,{base64.b64encode(found[0]).decode('ascii')}"
        self.cache[url] = value
        return value

    def stylesheet(self, url: str, depth: int = 0) -> str | None:
        found = self._get(url)
        if found is None:
            return None
        body, mime, charset = found
        if mime != "text/css":
            self.failed += 1
            return None
        return self.css(body.decode(charset or "utf-8", errors="replace"), url, depth + 1)

    def css(self, text: str, base: str, depth: int = 0) -> str:
        """Inline `@import`ed sheets and `url()` images and fonts; drop everything else."""

        def imported(match: re.Match[str]) -> str:
            target = next(g for g in match.groups()[:3] if g is not None)
            media = match.group(4).strip()
            if depth >= MAX_CSS_DEPTH:
                return ""
            sheet = self.stylesheet(urljoin(base, target.strip()), depth)
            if sheet is None:
                return ""
            return f"@media {media} {{\n{sheet}\n}}" if media else sheet

        def address(match: re.Match[str]) -> str:
            target = next((g for g in match.groups() if g is not None), "").strip()
            if target.startswith("#"):
                return match.group(0)
            if target.lower().startswith("data:"):
                return match.group(0) if _safe_data(target) else 'url("about:invalid")'
            inlined = self.data_uri(urljoin(base, target)) if target else None
            return f'url("{inlined}")' if inlined else 'url("about:invalid")'

        text = _CSS_IMPORT.sub(imported, text)
        text = _CSS_URL.sub(address, text)
        # Nothing may close the surrounding <style> element or comment.
        return text.replace("</", "<\\/").replace("<!--", "<\\!--")


_TAG = re.compile(r"[a-z][a-z0-9-]*(:[a-z][a-z0-9-]*)?")


def _safe_data(uri: str) -> bool:
    return bool(
        re.match(r"data:(image/(png|jpeg|gif|webp|avif|svg\+xml)|font/[a-z0-9]+)[;,]", uri, re.I)
    )


def _escape(value: str) -> str:
    return html.escape(value, quote=True)


class _Rewriter(HTMLParser):
    def __init__(self, archiver: Archiver, base: str, saved_at: str) -> None:
        super().__init__(convert_charrefs=False)
        self.archiver = archiver
        self.base = base
        self.saved_at = saved_at
        self.out: list[str] = []
        self.skip: list[str] = []
        self.style: list[str] | None = None
        self.style_attrs = ""
        self.head_done = False

    # -- helpers -------------------------------------------------------------------------------

    def _preamble(self) -> str:
        note = f"Saved by Bag of Holding from {self.base} at {self.saved_at}".replace("--", "- -")
        return (
            '<meta charset="utf-8">'
            f'<meta http-equiv="Content-Security-Policy" content="{POLICY}">'
            f"<!-- {note} -->"
        )

    def _ensure_head(self) -> None:
        if not self.head_done:
            self.out.append(self._preamble())
            self.head_done = True

    def _link(self, value: str) -> str | None:
        value = value.strip()
        if value.startswith("#"):
            return value
        absolute = urljoin(self.base, value)
        return absolute if urlsplit(absolute).scheme in SAFE_SCHEMES else None

    def _attrs(self, tag: str, attrs: list[tuple[str, str | None]]) -> str | None:
        """Cleaned attributes as markup."""
        values = {name.lower(): value for name, value in attrs}
        kept: list[tuple[str, str]] = []
        if tag == "img":
            source = values.get("src") or ""
            lazy = (
                values.get("data-src") or values.get("data-lazy-src") or values.get("data-original")
            )
            if lazy and (
                not source or source.startswith("data:") and len(source) < TINY_PLACEHOLDER
            ):
                source = lazy
            srcset = values.get("srcset") or ""
            if not source and srcset:
                source = srcset.split(",")[0].strip().split(" ")[0]
            inlined = None
            if source.startswith("data:"):
                inlined = source if _safe_data(source) else None
            elif source:
                inlined = self.archiver.data_uri(urljoin(self.base, source))
            kept.append(("src", inlined or "data:,"))
        for name, value in attrs:
            name = name.lower()
            if (
                name.startswith("on")
                or name in DROP_ATTRIBUTES
                or (tag == "img" and name == "src")
                or not re.fullmatch(r"[a-z_:][-a-z0-9_:.]*", name)
            ):
                continue
            if value is None:
                kept.append((name, ""))
                continue
            if name == "style":
                value = self.archiver.css(value, self.base)
            elif name in URL_ATTRIBUTES:
                if tag in {"a", "area"} and name == "href":
                    link = self._link(value)
                    if link is None:
                        continue
                    value = link
                elif value.strip().startswith("#"):
                    value = value.strip()
                else:
                    continue
            kept.append((name, value))
        if tag in {"a", "area"} and any(name == "href" for name, _ in kept):
            kept = [(n, v) for n, v in kept if n not in {"target", "rel"}]
            kept += [("target", "_blank"), ("rel", "noopener noreferrer")]
        return "".join(f' {name}="{_escape(value)}"' for name, value in kept)

    # -- parser callbacks ----------------------------------------------------------------------

    def handle_decl(self, decl: str) -> None:
        if decl.lower().startswith("doctype") and not self.out:
            self.out.append("<!DOCTYPE html>")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._start(tag, attrs, closed=False)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._start(tag, attrs, closed=True)

    def _start(self, tag: str, attrs: list[tuple[str, str | None]], closed: bool) -> None:
        if not _TAG.fullmatch(tag):
            # Broken markup such as `<scr<script>` is dropped, never echoed as a tag.
            return
        if self.skip:
            if tag == self.skip[-1] and not closed and tag not in VOID:
                self.skip.append(tag)
            return
        if tag in DROP_WITH_CONTENT:
            if not closed:
                self.skip.append(tag)
            return
        if tag in DROP_TAG:
            return
        if tag == "html":
            self.out.append("<html" + (self._attrs(tag, attrs) or "") + ">")
            return
        if tag == "head":
            self.out.append("<head>")
            self._ensure_head()
            return
        self._ensure_head()
        values = {name.lower(): value or "" for name, value in attrs}
        if tag == "meta" and ("charset" in values or "http-equiv" in values):
            return
        if tag == "link":
            relations = set(values.get("rel", "").lower().split())
            if "stylesheet" in relations and values.get("href"):
                sheet = self.archiver.stylesheet(urljoin(self.base, values["href"]))
                if sheet:
                    media = values.get("media", "").strip()
                    attr = f' media="{_escape(media)}"' if media else ""
                    self.out.append(f"<style{attr}>{sheet}</style>")
            return
        if tag == "style":
            self.style = []
            media = values.get("media", "").strip()
            self.style_attrs = f' media="{_escape(media)}"' if media else ""
            return
        cleaned = self._attrs(tag, attrs)
        if cleaned is None:
            return
        self.out.append(f"<{tag}{cleaned}{' /' if closed and tag not in VOID else ''}>")

    def handle_endtag(self, tag: str) -> None:
        if not _TAG.fullmatch(tag):
            return
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
            return
        if tag == "style" and self.style is not None:
            css = self.archiver.css("".join(self.style), self.base)
            self.out.append(f"<style{self.style_attrs}>{css}</style>")
            self.style = None
            return
        if tag in DROP_WITH_CONTENT or tag in DROP_TAG or tag in VOID:
            return
        self.out.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        if self.style is not None:
            self.style.append(data)
            return
        if data.strip():
            self._ensure_head()
        self.out.append(data.replace("<", "&lt;"))

    def handle_entityref(self, name: str) -> None:
        if not self.skip:
            target = self.style if self.style is not None else self.out
            target.append(f"&{name};" if re.fullmatch(r"[A-Za-z0-9]+", name) else "")

    def handle_charref(self, name: str) -> None:
        if not self.skip:
            target = self.style if self.style is not None else self.out
            target.append(f"&#{name};" if re.fullmatch(r"[xX]?[0-9A-Fa-f]+", name) else "")

    def handle_comment(self, data: str) -> None:
        return

    def handle_pi(self, data: str) -> None:
        return

    def unknown_decl(self, data: str) -> None:
        return


def build_archive(
    fetcher: UrlFetcher,
    page_url: str,
    page: str,
    *,
    scope: Scope = "same-site",
    max_resources: int = 80,
    max_bytes: int = 20 * 1024 * 1024,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[bytes, dict[str, int]]:
    """The standalone archive of `page` (already fetched from `page_url`) and its counts."""
    archiver = Archiver(fetcher, page_url, scope, max_resources, max_bytes, clock)
    rewriter = _Rewriter(archiver, page_url, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    rewriter.feed(page)
    rewriter.close()
    rewriter._ensure_head()
    if rewriter.style is not None:
        rewriter.out.append(f"<style>{archiver.css(''.join(rewriter.style), page_url)}</style>")
    return "".join(rewriter.out).encode("utf-8"), archiver.stats()

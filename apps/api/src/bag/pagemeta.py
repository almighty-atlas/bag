"""Local link metadata from a fetched HTML page (ADR-0031).

Reads Open Graph and Twitter ``<meta>`` tags, ``<meta name="description">``, ``<link
rel="canonical">``, the ``<title>`` and JSON-LD blocks from the page that ``url_fetch``
already downloaded under its SSRF, size, redirect and time limits. Nothing else is fetched:
image URLs are not kept, and no external provider is asked. Every value is plain text, bounded
and cleaned; URLs must be absolute http(s). Malformed or missing hints give fewer fields, never
an error.
"""

import json
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

from bag.fetch import clean_text

TEXT_LIMIT = 300
DESCRIPTION_LIMIT = 1000
URL_LIMIT = 2048
JSON_LD_LIMIT = 256 * 1024
JSON_LD_BLOCKS = 10
JSON_LD_DEPTH = 4

# Field -> hints in order of preference; the first one present wins and is recorded as origin.
PREFERENCE: dict[str, tuple[str, ...]] = {
    "title": ("og:title", "json-ld", "twitter:title", "html:title"),
    "description": ("og:description", "json-ld", "twitter:description", "meta:description"),
    "site_name": ("og:site_name", "json-ld", "application-name"),
    "page_type": ("og:type", "json-ld"),
    "canonical_url": ("link:canonical", "og:url", "json-ld"),
    "author": ("json-ld", "meta:author"),
    "published": ("json-ld", "article:published_time"),
}
META_KEYS = {
    "og:title",
    "og:description",
    "og:site_name",
    "og:type",
    "og:url",
    "twitter:title",
    "twitter:description",
    "description",
    "author",
    "application-name",
    "article:published_time",
}
JSON_LD_FIELDS = {
    "title": ("headline", "name"),
    "description": ("description",),
    "page_type": ("@type",),
    "canonical_url": ("url", "mainEntityOfPage"),
    "author": ("author",),
    "published": ("datePublished",),
    "site_name": ("publisher",),
}


class MetaExtractor(HTMLParser):
    """Collects head hints; tolerant of broken markup like every HTMLParser."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.canonical: str | None = None
        self.title: list[str] = []
        self.json_ld: list[str] = []
        self._json_ld_size = 0
        self._in_title = False
        self._in_json_ld = False
        self._script: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): value or "" for key, value in attrs}
        if tag == "meta":
            key = (values.get("property") or values.get("name") or "").strip().lower()
            if key == "description":
                key = "meta:description"
            elif key == "author":
                key = "meta:author"
            if key.removeprefix("meta:") in META_KEYS and key not in self.meta:
                self.meta[key] = values.get("content", "")
        elif tag == "link" and self.canonical is None:
            if "canonical" in values.get("rel", "").lower().split():
                self.canonical = values.get("href", "")
        elif tag == "title":
            self._in_title = True
        elif tag == "script":
            kind = values.get("type", "").split(";")[0].strip().lower()
            self._in_json_ld = kind == "application/ld+json" and len(self.json_ld) < JSON_LD_BLOCKS
            self._script = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag == "script" and self._in_json_ld:
            block = "".join(self._script)
            if self._json_ld_size + len(block) <= JSON_LD_LIMIT:
                self.json_ld.append(block)
                self._json_ld_size += len(block)
            self._in_json_ld = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title.append(data)
        elif self._in_json_ld:
            self._script.append(data)


def _text(value: Any, limit: int = TEXT_LIMIT) -> str | None:
    if isinstance(value, dict):
        value = value.get("name")
    if isinstance(value, list):
        value = next((entry for entry in map(_text, value) if entry), None)
    if not isinstance(value, str):
        return None
    cleaned = clean_text(value.replace("\n", " "), limit * 4)
    if cleaned is None:
        return None
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1].rstrip() + "…"


def _url(value: Any, base: str) -> str | None:
    if isinstance(value, dict):
        value = value.get("@id") or value.get("url")
    if not isinstance(value, str) or not value.strip():
        return None
    absolute = urljoin(base, value.strip())
    parts = urlsplit(absolute)
    if parts.scheme not in {"http", "https"} or not parts.hostname or len(absolute) > URL_LIMIT:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    return absolute


def _objects(value: Any, depth: int = 0) -> list[dict[str, Any]]:
    """JSON-LD nodes in document order: top-level objects, lists and @graph entries."""
    if depth > JSON_LD_DEPTH:
        return []
    if isinstance(value, list):
        return [node for entry in value for node in _objects(entry, depth + 1)]
    if not isinstance(value, dict):
        return []
    nodes = [value] if any(key in value for key in ("headline", "name", "description")) else []
    return nodes + _objects(value.get("@graph"), depth + 1)


# Nodes that describe the site or its parts, not the page's own entity.
SITE_TYPES = {
    "WebSite",
    "Organization",
    "BreadcrumbList",
    "ImageObject",
    "Person",
    "SiteNavigationElement",
}


def _types(node: dict[str, Any]) -> set[str]:
    kind = node.get("@type")
    if isinstance(kind, str):
        return {kind}
    if isinstance(kind, list):
        return {entry for entry in kind if isinstance(entry, str)}
    return set()


def _field(node: dict[str, Any], field: str, base: str) -> str | None:
    for key in JSON_LD_FIELDS[field]:
        raw = node.get(key)
        if field == "canonical_url":
            value = _url(raw, base)
        else:
            value = _text(raw, DESCRIPTION_LIMIT if field == "description" else TEXT_LIMIT)
        if value:
            return value
    return None


def _json_ld(blocks: list[str], base: str) -> dict[str, str]:
    nodes: list[dict[str, Any]] = []
    for block in blocks:
        try:
            nodes += _objects(json.loads(block))
        except (ValueError, RecursionError):
            continue
    # The page's own entity (Article, Recipe, Product, …) first, in document order; site nodes
    # only fill the site name, and never stand in for the page's title, type or address.
    own = [node for node in nodes if not _types(node) & SITE_TYPES]
    sites = [node for node in nodes if "WebSite" in _types(node) or "Organization" in _types(node)]
    found: dict[str, str] = {}
    for field in JSON_LD_FIELDS:
        for node in own:
            value = _field(node, field, base)
            if value:
                found[field] = value
                break
    if "site_name" not in found:
        for node in sites:
            value = _text(node.get("name"))
            if value:
                found["site_name"] = value
                break
    return found


def page_metadata(html_text: str, base_url: str) -> dict[str, Any]:
    """The preferred value of each field with its origin; empty when the page has no hints."""
    parser = MetaExtractor()
    try:
        parser.feed(html_text)
        parser.close()
    except (AssertionError, ValueError):
        pass  # keep whatever was collected before the markup broke
    candidates: dict[str, dict[str, str]] = {field: {} for field in PREFERENCE}
    for key, value in parser.meta.items():
        for field, hints in PREFERENCE.items():
            if key in hints or f"meta:{key}" in hints:
                hint = key if key in hints else f"meta:{key}"
                if field == "canonical_url":
                    url = _url(value, base_url)
                    if url:
                        candidates[field][hint] = url
                else:
                    limit = DESCRIPTION_LIMIT if field == "description" else TEXT_LIMIT
                    text = _text(value, limit)
                    if text:
                        candidates[field][hint] = text
    if parser.canonical is not None:
        url = _url(parser.canonical, base_url)
        if url:
            candidates["canonical_url"]["link:canonical"] = url
    title = _text(" ".join(parser.title))
    if title:
        candidates["title"]["html:title"] = title
    for field, value in _json_ld(parser.json_ld, base_url).items():
        candidates[field]["json-ld"] = value

    result: dict[str, Any] = {}
    origins: dict[str, str] = {}
    for field, hints in PREFERENCE.items():
        for hint in hints:
            if hint in candidates[field]:
                result[field] = candidates[field][hint]
                origins[field] = hint
                break
    if result:
        result["origins"] = origins
    return result

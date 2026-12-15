from datetime import date as Date
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AnyHttpUrl, AwareDatetime, BaseModel, ConfigDict, Field, field_validator


class CaptureMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = Field(default="api", min_length=1, max_length=100)
    user_note: str | None = None
    captured_at: AwareDatetime | None = None
    client_capture_id: UUID | None = None

    @field_validator("user_note", "source")
    @classmethod
    def postgres_text(cls, value: str | None) -> str | None:
        if value is not None:
            if "\x00" in value:
                raise ValueError("NUL characters cannot be stored as PostgreSQL text")
            value.encode("utf-8")
        return value


class TextCapture(CaptureMetadata):
    content: str = Field(min_length=1)
    kind: Literal["text"] = "text"

    @field_validator("content")
    @classmethod
    def valid_content(cls, value: str) -> str:
        cls.postgres_text(value)
        return value


class FileCapture(CaptureMetadata):
    kind: Literal["file"] = "file"


class UrlCapture(CaptureMetadata):
    url: str = Field(min_length=1, max_length=8192)
    kind: Literal["url"] = "url"

    @field_validator("url")
    @classmethod
    def valid_url(cls, value: str) -> str:
        cls.postgres_text(value)
        if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value) or "\\" in value:
            raise ValueError("URL must not contain whitespace, controls or backslashes")
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError("An absolute HTTP(S) URL is required")
        AnyHttpUrl(value)
        # Validate without replacing the original with a normalized URL.
        return value


def valid_name(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 100:
        raise ValueError("Name must be 1–100 characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Name must not contain control characters")
    value.encode("utf-8")
    return value


class NameCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str

    @field_validator("name")
    @classmethod
    def checked(cls, value: str) -> str:
        return valid_name(value)


def valid_query(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 500:
        raise ValueError("Query must be 1–500 characters")
    if "\x00" in value:
        raise ValueError("Query must not contain NUL")
    return value


class SavedSearchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    query: str

    @field_validator("name")
    @classmethod
    def checked_name(cls, value: str) -> str:
        return valid_name(value)

    @field_validator("query")
    @classmethod
    def checked_query(cls, value: str) -> str:
        return valid_query(value)


class SavedSearchUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    query: str | None = None

    @field_validator("name")
    @classmethod
    def checked_name(cls, value: str | None) -> str | None:
        return None if value is None else valid_name(value)

    @field_validator("query")
    @classmethod
    def checked_query(cls, value: str | None) -> str | None:
        return None if value is None else valid_query(value)


class SavedSearchResponse(BaseModel):
    id: UUID
    name: str
    query: str
    created_at: datetime


class NamedResponse(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    item_count: int


class ItemUpdate(BaseModel):
    """Fields a user may edit; absent fields stay unchanged, null clears."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=500)
    user_note: str | None = None
    language: Literal["de", "en"] | None = None
    tags: list[str] | None = Field(default=None, max_length=100)
    collections: list[str] | None = Field(default=None, max_length=100)

    @field_validator("title", "user_note")
    @classmethod
    def postgres_text(cls, value: str | None) -> str | None:
        return CaptureMetadata.postgres_text(value)

    @field_validator("tags", "collections")
    @classmethod
    def checked_names(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return sorted({valid_name(name) for name in value})


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=1024)


class SessionResponse(BaseModel):
    owner_id: UUID
    username: str | None
    display_name: str
    via: Literal["token", "session"]
    expires_at: datetime | None
    scopes: list[str] = ["capture", "read", "write"]


TokenScopeName = Literal["capture", "read", "write"]


def _all_scopes() -> list[TokenScopeName]:
    return ["capture", "read", "write"]


class TokenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    # Omitted: every scope, as before scopes existed (ADR-0034).
    scopes: list[TokenScopeName] = Field(default_factory=_all_scopes, min_length=1, max_length=3)
    expires_at: AwareDatetime | None = None

    @field_validator("name")
    @classmethod
    def checked(cls, value: str) -> str:
        return valid_name(value)


class TokenResponse(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None
    scopes: list[str]
    expires_at: datetime | None


class TokenCreated(TokenResponse):
    token: str


class CaptureResponse(BaseModel):
    id: UUID
    status: Literal["stored"] = "stored"
    processing_status: str
    duplicate_of: UUID | None = None


class LinkPreview(BaseModel):
    """Hints read from a saved page's own markup (ADR-0031); plain text, any field may be null."""

    title: str | None = None
    description: str | None = None
    site_name: str | None = None
    page_type: str | None = None
    canonical_url: str | None = None
    author: str | None = None
    published: str | None = None
    # Field -> the hint it came from, e.g. {"title": "og:title"}.
    origins: dict[str, str] = Field(default_factory=dict)
    fetched_at: str | None = None


class FieldSource(BaseModel):
    """Who last set an item field: "user", or the processor that filled it, and from what."""

    source: str
    origin: str | None = None
    at: datetime | None = None
    cleared: bool = False


class LinkCheck(BaseModel):
    """The link watcher's last look at a saved page (ADR-0041)."""

    # ok, changed, gone, unreachable, failing (not yet unreachable) or skipped.
    status: str
    checked_at: datetime
    # Since when the page has shown this status (for failing: since the first failure).
    since: datetime | None = None
    http_status: int | None = None
    # Word overlap 0–1 with the saved text; below 0.5 counts as changed.
    similarity: float | None = None
    final_url: str | None = None


class MailInfo(BaseModel):
    """A stored e-mail's envelope (ADR-0044), from its `mail_text` run."""

    sender: str | None = None
    sender_name: str | None = None
    recipients: list[str] = Field(default_factory=list)
    subject: str | None = None
    date: datetime | None = None
    attachments: list[str] = Field(default_factory=list)
    # Whether an HTML body is kept as the sandboxed snapshot (/items/{id}/snapshot).
    html: bool = False


class PageArchive(BaseModel):
    """The standalone archive of a saved page (ADR-0043), at /items/{id}/archive."""

    size_bytes: int
    # Images, stylesheets and fonts inlined; left out because of the site scope, the
    # limits, or because they failed or were of another type.
    resources: int
    foreign: int = 0
    over_limit: int = 0
    failed: int = 0
    scope: str


class RecognisedText(BaseModel):
    """The extracted text, or some PDF pages of it, was recognised by OCR (ADR-0040)."""

    # 1-based PDF pages read by OCR; null when the whole text comes from an image.
    pages: list[int] | None
    # Mean word confidence 0–100 of an image's text.
    confidence: float | None


class ItemResponse(BaseModel):
    id: UUID
    kind: str
    source: str
    source_url: str | None
    title: str | None
    content: str | None
    user_note: str | None
    mime_type: str | None
    original_filename: str | None
    content_hash: str | None
    extracted_text: str | None
    language: str | None
    tags: list[str]
    collections: list[str]
    processing_status: str
    # Whether GET /items/{id}/thumbnail has a stored preview to try; see bag.preview.
    thumbnail_available: bool
    # Set while the item is on the Merkliste (ADR-0028).
    pinned_at: datetime | None
    # When the owner wants to see it again (Wiedervorlage, ADR-0045); due once it has passed.
    remind_at: datetime | None = None
    # Page hints of a saved link and the source of each set field (ADR-0031).
    link: LinkPreview | None = None
    field_sources: dict[str, FieldSource] = Field(default_factory=dict)
    recognised: RecognisedText | None = None
    link_check: LinkCheck | None = None
    archive: PageArchive | None = None
    mail: MailInfo | None = None
    created_at: datetime
    captured_at: datetime
    updated_at: datetime


class ItemSummary(BaseModel):
    id: UUID
    kind: str
    source: str
    title: str | None
    user_note: str | None
    mime_type: str | None
    original_filename: str | None
    source_url: str | None
    excerpt: str | None
    language: str | None
    tags: list[str]
    collections: list[str]
    processing_status: str
    thumbnail_available: bool
    # A saved link's page description and site name (ADR-0031); null for other kinds.
    link_description: str | None = None
    link_site: str | None = None
    # `gone`, `unreachable` or `changed` from the link watcher (ADR-0041); else null.
    link_status: str | None = None
    pinned_at: datetime | None
    remind_at: datetime | None = None
    created_at: datetime
    captured_at: datetime
    updated_at: datetime
    deleted_at: datetime | None


class ItemPage(BaseModel):
    items: list[ItemSummary]
    next_cursor: UUID | None


class PinnedPage(BaseModel):
    """The Merkliste, newest pin first; paged by offset because it stays small."""

    items: list[ItemSummary]
    next_offset: int | None


class ReminderRequest(BaseModel):
    """Remind me at this time (ADR-0045): timezone-aware, at most ten years ahead."""

    model_config = ConfigDict(extra="forbid")

    at: AwareDatetime


class ReminderPage(BaseModel):
    """Items with a reminder, soonest first; paged by offset because the list stays small."""

    items: list[ItemSummary]
    next_offset: int | None


class LinkedItem(ItemSummary):
    """An item linked to another one (ADR-0030), with the time the link was made."""

    linked_at: datetime


class LinkPage(BaseModel):
    """Live items linked to one item, newest link first."""

    items: list[LinkedItem]
    next_offset: int | None


MatchedField = Literal["title", "filename", "tag", "note", "url", "content"]


class SearchResult(ItemSummary):
    rank: float
    snippet: str
    # Fields that contain at least one query word, in display order; empty when a result
    # was found by exclusion only. Never a guess: each entry was checked against the query.
    matched_fields: list[MatchedField]
    # For a PDF that matched in its text: the first page (from 1) holding a query word, whose
    # text the snippet then comes from (ADR-0039); else None.
    page: int | None = None


class QueryFilter(BaseModel):
    # A filter the query language understood (ADR-0038): `name` is kind, mime, tag,
    # collection, site, after, before, year, is or has; `token` is the words as typed.
    name: str
    value: str
    negated: bool
    token: str


class TimelineDay(BaseModel):
    date: Date
    count: int


class TimelineYear(BaseModel):
    year: int
    count: int


class Timeline(BaseModel):
    # Live items per local day of one year, and per year overall (vision F-03).
    year: int
    time_zone: str
    days: list[TimelineDay]
    years: list[TimelineYear]


class OnThisDayYear(BaseModel):
    year: int
    date: Date
    items: list[ItemSummary]
    # More items were captured that day than are listed.
    more: bool


class OnThisDay(BaseModel):
    date: Date
    years: list[OnThisDayYear]


class PageText(BaseModel):
    page: int
    # Pages in the PDF, and pages whose text was extracted (fewer when truncated).
    pages: int
    extracted_pages: int
    text: str


class SearchPage(BaseModel):
    results: list[SearchResult]
    next_offset: int | None
    # The full-text part of the query and the filters taken out of it.
    text: str = ""
    filters: list[QueryFilter] = []


class Facet(BaseModel):
    value: str
    count: int
    # The query word that narrows the search to this value, e.g. `art:pdf`.
    token: str


class SearchFacets(BaseModel):
    # Counted over at most `FACET_CAP` hits, newest first; `capped` says the limit was reached.
    total: int
    capped: bool
    kind: list[Facet]
    year: list[Facet]
    tag: list[Facet]
    site: list[Facet]


class ProcessingRunResponse(BaseModel):
    processor: str
    status: str
    attempts: int
    last_error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    # Why a skipped run did nothing, as a stable token such as "too_large"; else null.
    skip_reason: str | None = None

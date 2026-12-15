/** Typed client for the Bag API. Cookies carry the session; every request adds the CSRF header. */

export type LinkStatus =
  | "ok"
  | "changed"
  | "gone"
  | "unreachable"
  | "failing"
  | "skipped";

export interface MailInfo {
  sender: string | null;
  sender_name: string | null;
  recipients: string[];
  subject: string | null;
  date: string | null;
  attachments: string[];
  html: boolean;
}

export interface PageArchive {
  size_bytes: number;
  resources: number;
  foreign: number;
  over_limit: number;
  failed: number;
  scope: string;
}

export interface LinkCheck {
  status: LinkStatus;
  checked_at: string;
  since: string | null;
  http_status: number | null;
  similarity: number | null;
  final_url: string | null;
}

export interface ItemSummary {
  id: string;
  kind: string;
  source: string;
  title: string | null;
  user_note: string | null;
  mime_type: string | null;
  original_filename: string | null;
  source_url: string | null;
  /** Server-bounded plain-text preview of a text original; null for other kinds. */
  excerpt: string | null;
  language: string | null;
  tags: string[];
  collections: string[];
  processing_status: string;
  /** A stored preview exists to try; a hint only, loading it can still fail (see thumbnail.tsx). */
  thumbnail_available: boolean;
  /** Set while the item is on the Merkliste (ADR-0028). */
  pinned_at: string | null;
  /** When the owner wants to see it again (Wiedervorlage, ADR-0045); due once passed. */
  remind_at?: string | null;
  /** A saved link's page description and site name (ADR-0031); null for other kinds. */
  link_description?: string | null;
  link_site?: string | null;
  /** The link watcher's verdict when worth a badge: gone, unreachable or changed (ADR-0041). */
  link_status?: LinkStatus | null;
  created_at: string;
  captured_at: string;
  updated_at: string;
  deleted_at: string | null;
}

/** Hints read from a saved page's own markup (ADR-0031); plain text, any field may be null. */
export interface LinkPreview {
  title: string | null;
  description: string | null;
  site_name: string | null;
  page_type: string | null;
  canonical_url: string | null;
  author: string | null;
  published: string | null;
  /** Field -> hint it came from, e.g. "og:title". */
  origins: Record<string, string>;
  fetched_at: string | null;
}

/** Who last set an item field: "user", or the processor that filled it. */
export interface FieldSource {
  source: string;
  origin: string | null;
  at: string | null;
  cleared: boolean;
}

export interface ItemDetail {
  id: string;
  kind: string;
  source: string;
  source_url: string | null;
  title: string | null;
  content: string | null;
  user_note: string | null;
  mime_type: string | null;
  original_filename: string | null;
  content_hash: string | null;
  extracted_text: string | null;
  language: string | null;
  tags: string[];
  collections: string[];
  processing_status: string;
  thumbnail_available: boolean;
  pinned_at: string | null;
  remind_at?: string | null;
  link?: LinkPreview | null;
  field_sources?: Record<string, FieldSource>;
  /** Envelope of a stored e-mail (ADR-0044); html means the HTML body is the snapshot. */
  mail?: MailInfo | null;
  /** The standalone archive of a saved page, when one was made (ADR-0043). */
  archive?: PageArchive | null;
  /** The link watcher's last look at a saved page (ADR-0041). */
  link_check?: LinkCheck | null;
  /** Set when the extracted text, or some PDF pages of it, came from OCR (ADR-0040). */
  recognised?: { pages: number[] | null; confidence: number | null } | null;
  created_at: string;
  captured_at: string;
  updated_at: string;
}

/** A field in which a search result contains at least one query word. */
export type MatchedField =
  | "title"
  | "filename"
  | "tag"
  | "note"
  | "url"
  | "content";

export interface SearchResult extends ItemSummary {
  rank: number;
  snippet: string;
  matched_fields: MatchedField[];
  /** For a PDF that matched in its text: the first page with a query word (ADR-0039). */
  page?: number | null;
}

export interface PageText {
  page: number;
  pages: number;
  extracted_pages: number;
  text: string;
}

/** A filter the search language took out of the query (ADR-0038); `token` is the words as typed. */
export interface QueryFilter {
  name:
    | "kind"
    | "mime"
    | "tag"
    | "collection"
    | "site"
    | "after"
    | "before"
    | "year"
    | "is"
    | "has";
  value: string;
  negated: boolean;
  token: string;
}

export interface SearchPage {
  results: SearchResult[];
  next_offset: number | null;
  /** The full-text part of the query; older servers omit it and the filters. */
  text?: string;
  filters?: QueryFilter[];
}

export interface Facet {
  value: string;
  count: number;
  /** The query word that narrows the search to this value, e.g. `art:pdf`; empty if none. */
  token: string;
}

export interface SearchFacets {
  total: number;
  capped: boolean;
  kind: Facet[];
  year: Facet[];
  tag: Facet[];
  site: Facet[];
}

export interface Timeline {
  year: number;
  time_zone: string;
  days: { date: string; count: number }[];
  years: { year: number; count: number }[];
}

export interface OnThisDay {
  date: string;
  years: { year: number; date: string; items: ItemSummary[]; more: boolean }[];
}

export interface SavedSearch {
  id: string;
  name: string;
  query: string;
  created_at: string;
}

/** An item linked to another one (ADR-0030), with the time the link was made. */
export interface LinkedItem extends ItemSummary {
  linked_at: string;
}

export interface ProcessingRun {
  processor: string;
  status: string;
  attempts: number;
  last_error: string | null;
  started_at: string | null;
  finished_at: string | null;
  /** Why a skipped run did nothing, as a stable token such as "too_large"; else null. */
  skip_reason?: string | null;
}

export interface Session {
  owner_id: string;
  username: string | null;
  display_name: string;
  via: "token" | "session";
  expires_at: string | null;
  /** What the caller may do; older servers omit it, which means everything. */
  scopes?: TokenScope[];
}

export interface CaptureResult {
  id: string;
  status: "stored";
  processing_status: string;
  duplicate_of: string | null;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-Bag-Csrf", "1");
  if (init.body !== undefined && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(path, {
    ...init,
    headers,
    credentials: "same-origin",
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // Non-JSON error bodies keep the status text.
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  session: () => request<Session>("/api/v1/session"),
  login: (username: string, password: string) =>
    request<Session>("/api/v1/session", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  logout: () => request<void>("/api/v1/session", { method: "DELETE" }),
  items: (params: Record<string, string>) =>
    request<{ items: ItemSummary[]; next_cursor: string | null }>(
      `/api/v1/items?${new URLSearchParams(params)}`,
    ),
  search: (params: Record<string, string>) =>
    request<SearchPage>(`/api/v1/search?${new URLSearchParams(params)}`),
  facets: (params: Record<string, string>) =>
    request<SearchFacets>(
      `/api/v1/search/facets?${new URLSearchParams(params)}`,
    ),
  timeline: (params: Record<string, string>) =>
    request<Timeline>(`/api/v1/timeline?${new URLSearchParams(params)}`),
  onThisDay: (params: Record<string, string>) =>
    request<OnThisDay>(
      `/api/v1/timeline/on-this-day?${new URLSearchParams(params)}`,
    ),
  savedSearches: () => request<SavedSearch[]>("/api/v1/searches"),
  saveSearch: (name: string, query: string) =>
    request<SavedSearch>("/api/v1/searches", {
      method: "POST",
      body: JSON.stringify({ name, query }),
    }),
  forgetSearch: (id: string) =>
    request<void>(`/api/v1/searches/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  item: (id: string) =>
    request<ItemDetail>(`/api/v1/items/${encodeURIComponent(id)}`),
  page: (id: string, page: number) =>
    request<PageText>(
      `/api/v1/items/${encodeURIComponent(id)}/pages/${encodeURIComponent(String(page))}`,
    ),
  processing: (id: string) =>
    request<ProcessingRun[]>(
      `/api/v1/items/${encodeURIComponent(id)}/processing`,
    ),
  reprocess: (id: string) =>
    request<ProcessingRun[]>(
      `/api/v1/items/${encodeURIComponent(id)}/reprocess`,
      { method: "POST" },
    ),
  // Callers pass the key so a retry of the same capture replays it instead of duplicating (see retry.ts).
  captureText: (
    content: string,
    userNote: string | null,
    clientCaptureId: string,
  ) =>
    request<CaptureResult>("/api/v1/capture/text", {
      method: "POST",
      body: JSON.stringify({
        content,
        user_note: userNote,
        source: "web",
        client_capture_id: clientCaptureId,
      }),
    }),
  captureUrl: (url: string, userNote: string | null, clientCaptureId: string) =>
    request<CaptureResult>("/api/v1/capture/url", {
      method: "POST",
      body: JSON.stringify({
        url,
        user_note: userNote,
        source: "web",
        client_capture_id: clientCaptureId,
      }),
    }),
  captureFile: (
    file: File,
    userNote: string | null,
    clientCaptureId: string,
  ) => {
    const form = new FormData();
    form.append("file", file, file.name);
    form.append(
      "metadata",
      JSON.stringify({
        user_note: userNote,
        source: "web",
        client_capture_id: clientCaptureId,
      }),
    );
    return request<CaptureResult>("/api/v1/capture/file", {
      method: "POST",
      body: form,
    });
  },
  update: (
    id: string,
    patch: Partial<
      Pick<
        ItemDetail,
        "title" | "user_note" | "language" | "tags" | "collections"
      >
    >,
  ) =>
    request<ItemDetail>(`/api/v1/items/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  trash: (id: string) =>
    request<void>(`/api/v1/items/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  restore: (id: string) =>
    request<ItemDetail>(`/api/v1/items/${encodeURIComponent(id)}/restore`, {
      method: "POST",
    }),
  pin: (id: string) =>
    request<ItemDetail>(`/api/v1/items/${encodeURIComponent(id)}/pin`, {
      method: "PUT",
    }),
  unpin: (id: string) =>
    request<ItemDetail>(`/api/v1/items/${encodeURIComponent(id)}/pin`, {
      method: "DELETE",
    }),
  pins: (params: Record<string, string>) =>
    request<{ items: ItemSummary[]; next_offset: number | null }>(
      `/api/v1/pins?${new URLSearchParams(params)}`,
    ),
  mentionedIn: (id: string) =>
    request<{ items: LinkedItem[]; next_offset: number | null }>(
      `/api/v1/items/${encodeURIComponent(id)}/mentioned-in`,
    ),
  remind: (id: string, at: string) =>
    request<ItemDetail>(`/api/v1/items/${encodeURIComponent(id)}/reminder`, {
      method: "PUT",
      body: JSON.stringify({ at }),
    }),
  unremind: (id: string) =>
    request<ItemDetail>(`/api/v1/items/${encodeURIComponent(id)}/reminder`, {
      method: "DELETE",
    }),
  reminders: (params: Record<string, string>) =>
    request<{ items: ItemSummary[]; next_offset: number | null }>(
      `/api/v1/reminders?${new URLSearchParams(params)}`,
    ),
  links: (id: string, params: Record<string, string> = {}) =>
    request<{ items: LinkedItem[]; next_offset: number | null }>(
      `/api/v1/items/${encodeURIComponent(id)}/links?${new URLSearchParams(params)}`,
    ),
  link: (id: string, other: string) =>
    request<LinkedItem>(
      `/api/v1/items/${encodeURIComponent(id)}/links/${encodeURIComponent(other)}`,
      {
        method: "PUT",
      },
    ),
  unlink: (id: string, other: string) =>
    request<void>(
      `/api/v1/items/${encodeURIComponent(id)}/links/${encodeURIComponent(other)}`,
      {
        method: "DELETE",
      },
    ),
};

/** What a token may do (ADR-0034): save, read, or change and delete. */
export type TokenScope = "capture" | "read" | "write";

export interface ApiToken {
  id: string;
  name: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
  scopes: TokenScope[];
  expires_at: string | null;
}

export const tokens = {
  list: () => request<ApiToken[]>("/api/v1/tokens"),
  create: (
    name: string,
    scopes: TokenScope[],
    expiresAt: string | null = null,
  ) =>
    request<ApiToken & { token: string }>("/api/v1/tokens", {
      method: "POST",
      body: JSON.stringify({
        name,
        scopes,
        ...(expiresAt ? { expires_at: expiresAt } : {}),
      }),
    }),
  revoke: (id: string) =>
    request<void>(`/api/v1/tokens/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
};

export interface NamedEntry {
  id: string;
  name: string;
  created_at: string;
  item_count: number;
}

export type NamedKind = "tag" | "collection";

export const organize = {
  list: (kind: NamedKind) => request<NamedEntry[]>(`/api/v1/${kind}s`),
  rename: (kind: NamedKind, id: string, name: string) =>
    request<NamedEntry>(`/api/v1/${kind}s/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    }),
  remove: (kind: NamedKind, id: string) =>
    request<void>(`/api/v1/${kind}s/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
};

export const contentUrl = (id: string): string =>
  `/api/v1/items/${encodeURIComponent(id)}/content`;
/** The only URL an image preview may load: a re-encoded WebP, never the original (ADR-0023). */
export const thumbnailUrl = (id: string): string =>
  `/api/v1/items/${encodeURIComponent(id)}/thumbnail`;
export const snapshotUrl = (id: string): string =>
  `/api/v1/items/${encodeURIComponent(id)}/snapshot`;

/** The standalone page archive with images, styles and fonts inlined (ADR-0043). */
export const archiveUrl = (id: string): string =>
  `/api/v1/items/${encodeURIComponent(id)}/archive`;

/** Absolute http(s) URL on a single line: capture it as a link instead of text. */
export const looksLikeUrl = (text: string): boolean =>
  /^https?:\/\/\S+$/i.test(text.trim()) && !text.trim().includes("\n");

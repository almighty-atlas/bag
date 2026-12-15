/**
 * The Bag of Holding API as the extension uses it: captures with an Idempotency-Key that
 * every retry reuses, and the neutral link between a quote and its page (ADR-0030).
 * No browser APIs here, so it runs in tests as it runs in the extension.
 */

export type Scope = "capture" | "read" | "write";

export interface Settings {
  /** Server origin without trailing slash, e.g. https://bag.example.org */
  url: string;
  token: string;
  /** What the token may do, as the server reported when the options were saved. */
  scopes: Scope[];
}

export interface Captured {
  id: string;
  duplicate_of?: string | null;
}

export class BagError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export type Fetch = (url: string, init: RequestInit) => Promise<Response>;

const RETRY_STATUSES = new Set([408, 500, 502, 503, 504]);
export const SOURCE = "extension";

export function normalizeUrl(value: string): string {
  const url = new URL(value.trim());
  if (url.protocol !== "https:" && url.protocol !== "http:") throw new Error("Nur http(s)-Adressen");
  if (url.search || url.hash) throw new Error("Die Adresse darf keine ? oder # enthalten");
  return url.href.replace(/\/+$/, "");
}

/** The pattern host permissions are requested for: just the Bag's origin. */
export const originPattern = (url: string): string => `${new URL(url).origin}/*`;

export class Bag {
  constructor(
    private readonly settings: Pick<Settings, "url" | "token">,
    private readonly fetcher: Fetch = (url, init) => fetch(url, init),
    private readonly options: { retries?: number; wait?: (ms: number) => Promise<void>; newKey?: () => string } = {},
  ) {}

  private async send(path: string, init: RequestInit, retry: boolean): Promise<Response> {
    const retries = retry ? (this.options.retries ?? 3) : 0;
    const wait = this.options.wait ?? ((ms: number) => new Promise((resolve) => setTimeout(resolve, ms)));
    const headers = new Headers(init.headers);
    headers.set("Authorization", `Bearer ${this.settings.token}`);
    for (let attempt = 0; ; attempt += 1) {
      let response: Response | null = null;
      try {
        // No cookies: the token alone identifies the client.
        response = await this.fetcher(`${this.settings.url}${path}`, { ...init, headers, credentials: "omit" });
      } catch (error: unknown) {
        if (attempt >= retries) throw new BagError(0, `Server nicht erreichbar (${String(error)})`);
      }
      if (response !== null) {
        if (response.ok) return response;
        if (attempt >= retries || !RETRY_STATUSES.has(response.status)) {
          throw new BagError(response.status, await detail(response));
        }
      }
      await wait(1000 * 2 ** attempt);
    }
  }

  async session(): Promise<{ display_name: string; scopes?: Scope[] }> {
    return (await this.send("/api/v1/session", {}, false)).json();
  }

  private async json(path: string, body: unknown, key: string): Promise<Captured> {
    const init = {
      method: "POST",
      headers: { "Content-Type": "application/json", "Idempotency-Key": key },
      body: JSON.stringify(body),
    };
    return (await this.send(path, init, true)).json();
  }

  captureText(content: string, note: string | null, key = this.key()): Promise<Captured> {
    return this.json("/api/v1/capture/text", { content, user_note: note, source: SOURCE }, key);
  }

  captureUrl(url: string, note: string | null, key = this.key()): Promise<Captured> {
    return this.json("/api/v1/capture/url", { url, user_note: note, source: SOURCE }, key);
  }

  async captureFile(file: Blob, name: string, note: string | null, key = this.key()): Promise<Captured> {
    const form = new FormData();
    form.append("file", file, name);
    form.append("metadata", JSON.stringify({ user_note: note, source: SOURCE }));
    const init = { method: "POST", headers: { "Idempotency-Key": key }, body: form };
    return (await this.send("/api/v1/capture/file", init, true)).json();
  }

  /** Links two items; repeating it is harmless (the server keeps one link per pair). */
  async link(a: string, b: string): Promise<void> {
    await this.send(`/api/v1/items/${encodeURIComponent(a)}/links/${encodeURIComponent(b)}`, { method: "PUT" }, true);
  }

  private key(): string {
    return this.options.newKey?.() ?? crypto.randomUUID();
  }
}

async function detail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
  } catch {
    // Not JSON: the status line says enough.
  }
  return `HTTP ${response.status}`;
}

/** What a click asks for; built from the context menu or the toolbar button. */
export type Plan =
  | { kind: "page"; url: string; title: string }
  | { kind: "link"; url: string; text: string; page: string }
  | { kind: "selection"; text: string; page: string; title: string }
  | { kind: "image"; src: string; page: string; title: string };

export interface MenuInfo {
  menuItemId: string | number;
  selectionText?: string;
  linkUrl?: string;
  srcUrl?: string;
  pageUrl?: string;
}

const savable = (url: string | undefined): url is string => !!url && /^https?:\/\//i.test(url);

export function planFromMenu(info: MenuInfo, tab: { url?: string; title?: string } | undefined): Plan | null {
  const page = info.pageUrl ?? tab?.url ?? "";
  const title = tab?.title ?? "";
  switch (info.menuItemId) {
    case "bag-selection":
      return info.selectionText?.trim() ? { kind: "selection", text: info.selectionText, page, title } : null;
    case "bag-link":
      return savable(info.linkUrl) ? { kind: "link", url: info.linkUrl, text: info.selectionText ?? "", page } : null;
    case "bag-image":
      return savable(info.srcUrl) ? { kind: "image", src: info.srcUrl, page, title } : null;
    case "bag-page":
      return savable(page) ? { kind: "page", url: page, title } : null;
    default:
      return null;
  }
}

/** The toolbar button or shortcut: the selection when there is one, else the page. */
export function planFromTab(tab: { url?: string; title?: string }, selection: string): Plan | null {
  const page = tab.url ?? "";
  if (selection.trim()) return { kind: "selection", text: selection, page, title: tab.title ?? "" };
  return savable(page) ? { kind: "page", url: page, title: tab.title ?? "" } : null;
}

export const quoteNote = (title: string, page: string): string => `Zitat aus ${title.trim() || page}`;

export interface Saved {
  ids: string[];
  /** The selection and its page were linked (only with the write scope). */
  linked: boolean;
  duplicate: boolean;
}

/**
 * Carries out a plan. A selection becomes a text item ("Zitat aus <Titel>") plus the page as
 * URL item, linked to each other when the token may write; both were saved in one gesture.
 * An image is downloaded by the extension and sent as a file when `loadImage` can get it,
 * else its address is saved as a link.
 */
export async function execute(
  plan: Plan,
  bag: Bag,
  scopes: Scope[],
  loadImage: (src: string) => Promise<Blob | null> = async () => null,
): Promise<Saved> {
  switch (plan.kind) {
    case "page": {
      const item = await bag.captureUrl(plan.url, null);
      return { ids: [item.id], linked: false, duplicate: !!item.duplicate_of };
    }
    case "link": {
      const note = plan.text.trim() ? plan.text.trim() : null;
      const item = await bag.captureUrl(plan.url, note);
      return { ids: [item.id], linked: false, duplicate: !!item.duplicate_of };
    }
    case "selection": {
      const quote = await bag.captureText(plan.text, quoteNote(plan.title, plan.page));
      if (!savable(plan.page)) return { ids: [quote.id], linked: false, duplicate: !!quote.duplicate_of };
      const page = await bag.captureUrl(plan.page, null);
      const linked = scopes.includes("write");
      if (linked) await bag.link(quote.id, page.id);
      return { ids: [quote.id, page.id], linked, duplicate: !!quote.duplicate_of };
    }
    case "image": {
      const blob = await loadImage(plan.src).catch(() => null);
      const note = plan.title.trim() ? `Bild aus ${plan.title.trim()}` : null;
      const item = blob
        ? await bag.captureFile(blob, imageName(plan.src, blob.type), note)
        : await bag.captureUrl(plan.src, note);
      return { ids: [item.id], linked: false, duplicate: !!item.duplicate_of };
    }
  }
}

const EXTENSIONS: Record<string, string> = {
  "image/jpeg": ".jpg",
  "image/png": ".png",
  "image/gif": ".gif",
  "image/webp": ".webp",
  "image/svg+xml": ".svg",
  "image/avif": ".avif",
};

/** A file name for a downloaded image: the last path segment, with an extension that fits. */
export function imageName(src: string, type: string): string {
  let base = "bild";
  try {
    base = decodeURIComponent(new URL(src).pathname.split("/").pop() ?? "") || "bild";
  } catch {
    // Keep the default.
  }
  base = base.replace(/[\\/:*?"<>|\u0000-\u001f]/g, "_").slice(0, 120);
  const extension = EXTENSIONS[type];
  return extension && !base.toLowerCase().endsWith(extension) && !/\.[a-z0-9]{2,5}$/i.test(base) ? base + extension : base;
}

// @vitest-environment happy-dom
import { act } from "preact/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { QueryFilter, SavedSearch } from "./api";
import { FEED, parseRoute } from "./app";
import { Feed } from "./feed";
import { filterLabel, withToken, withoutToken } from "./search-tools";
import { hit, mount, settle, stubFetch, summary, unmountAll } from "./test-ui";

const A = "01a0de51-0fcc-7089-ae37-1a0e48153325";
const PDF: QueryFilter = {
  name: "mime",
  value: "application/pdf",
  negated: false,
  token: "art:pdf",
};

beforeEach(() => {
  location.hash = "#/";
});

afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});

const button = (root: ParentNode, text: string) =>
  [...root.querySelectorAll<HTMLButtonElement>("button")].find((b) =>
    b.textContent?.includes(text),
  );

function server(saved: SavedSearch[] = []) {
  const state = { saved: [...saved] };
  const calls = stubFetch((url, init) => {
    const method = init?.method ?? "GET";
    if (url.pathname === "/api/v1/search") {
      return {
        results: [hit(summary({ id: A, title: "Steuerbescheid" }))],
        next_offset: null,
        text: "steuer",
        filters: url.searchParams.get("q")?.includes("art:pdf") ? [PDF] : [],
      };
    }
    if (url.pathname === "/api/v1/search/facets") {
      return {
        total: 3,
        capped: false,
        kind: [
          { value: "pdf", count: 2, token: "art:pdf" },
          { value: "text", count: 3, token: "art:text" },
        ],
        year: [{ value: "2025", count: 1, token: "jahr:2025" }],
        tag: [],
        site: [],
      };
    }
    if (url.pathname === "/api/v1/searches" && method === "POST") {
      const body = JSON.parse(String(init?.body)) as {
        name: string;
        query: string;
      };
      const entry = { id: "s2", created_at: "2026-12-01T00:00:00Z", ...body };
      state.saved.push(entry);
      return entry;
    }
    if (url.pathname === "/api/v1/searches") return state.saved;
    if (url.pathname.startsWith("/api/v1/searches/") && method === "DELETE") {
      state.saved = state.saved.filter(
        (entry) => !url.pathname.endsWith(entry.id),
      );
      return {};
    }
    if (url.pathname === "/api/v1/items")
      return { items: [], next_cursor: null };
    if (
      url.pathname === "/api/v1/tags" ||
      url.pathname === "/api/v1/collections"
    )
      return [];
    return undefined;
  });
  return { calls, state };
}

describe("query helpers", () => {
  it("labels filters in German, negated ones with 'nicht'", () => {
    expect(filterLabel(PDF)).toBe("Art: PDF");
    expect(
      filterLabel({
        name: "site",
        value: "elster.de",
        negated: true,
        token: "-site:elster.de",
      }),
    ).toBe("nicht Seite: elster.de");
    expect(
      filterLabel({
        name: "has",
        value: "note",
        negated: false,
        token: "hat:notiz",
      }),
    ).toBe("hat Notiz");
    expect(
      filterLabel({
        name: "is",
        value: "pinned",
        negated: false,
        token: "ist:gemerkt",
      }),
    ).toBe("gemerkt");
    expect(
      filterLabel({
        name: "is",
        value: "link_broken",
        negated: true,
        token: "-ist:offline",
      }),
    ).toBe("nicht Seite offline");
    expect(
      filterLabel({
        name: "is",
        value: "link_changed",
        negated: false,
        token: "ist:verändert",
      }),
    ).toBe("Seite verändert");
    expect(
      filterLabel({
        name: "year",
        value: "2025-03",
        negated: false,
        token: "jahr:2025-03",
      }),
    ).toBe("Zeitraum: 2025-03");
  });

  it("adds and removes words without duplicates or stray spaces", () => {
    expect(withToken("steuer", "art:pdf")).toBe("steuer art:pdf");
    expect(withToken("steuer art:pdf", "art:pdf")).toBe("steuer art:pdf");
    expect(withToken("steuer", "")).toBe("steuer");
    expect(withoutToken("steuer art:pdf  2025", "art:pdf")).toBe("steuer 2025");
    expect(withoutToken('x tag:"Umzug 2026"', 'tag:"Umzug 2026"')).toBe("x");
    expect(withoutToken("x", "art:pdf")).toBe("x");
  });
});

describe("search page", () => {
  it("sends the time zone and shows recognised filters as removable chips", async () => {
    const { calls } = server();
    const route = parseRoute("#/?q=steuer%20art%3Apdf");
    const root = await mount(
      <Feed route={route as typeof FEED} share={null} />,
    );
    expect(
      calls.some(
        (call) =>
          call.startsWith("GET /api/v1/search?") && call.includes("tz="),
      ),
    ).toBe(true);
    const chips = root.querySelector('[aria-label="Erkannte Filter"]');
    expect(chips?.textContent).toContain("Art: PDF");
    await act(() => button(chips!, "✕")!.click());
    expect(parseRoute(location.hash)).toMatchObject({ query: "steuer" });
  });

  it("offers facets that narrow, leaving out those every hit shares", async () => {
    server();
    const root = await mount(
      <Feed route={{ ...FEED, query: "steuer" }} share={null} />,
    );
    const facets = root.querySelector('[aria-label="Treffer eingrenzen"]')!;
    expect(facets.textContent).toContain("PDF 2");
    expect(facets.textContent).toContain("2025");
    expect(facets.textContent).not.toContain("Text");
    await act(() => button(facets, "PDF")!.click());
    expect(parseRoute(location.hash)).toMatchObject({
      query: "steuer art:pdf",
    });
  });

  it("saves the current search under a name and lists it as a link", async () => {
    const { state } = server();
    const root = await mount(
      <Feed route={{ ...FEED, query: "steuer art:pdf" }} share={null} />,
    );
    await act(() => button(root, "Suche speichern")!.click());
    const input = root.querySelector<HTMLInputElement>(
      "form.save-search input",
    )!;
    expect(input.value).toBe("steuer art:pdf");
    await act(() => {
      input.value = "Steuer-PDFs";
      input.dispatchEvent(new Event("input"));
    });
    await act(() =>
      root.querySelector<HTMLFormElement>("form.save-search")!.requestSubmit(),
    );
    await settle();
    expect(state.saved.map((entry) => [entry.name, entry.query])).toEqual([
      ["Steuer-PDFs", "steuer art:pdf"],
    ]);
    const link = root.querySelector<HTMLAnchorElement>(
      '[aria-label="Gespeicherte Suchen"] a',
    )!;
    expect(link.textContent).toBe("Steuer-PDFs");
    expect(link.getAttribute("aria-current")).toBe("page");
    expect(parseRoute(link.getAttribute("href")!)).toMatchObject({
      query: "steuer art:pdf",
    });
    // Already saved: no second offer.
    expect(button(root, "Suche speichern")).toBeUndefined();
  });

  it("forgets a saved search only after confirmation", async () => {
    const { state } = server([
      {
        id: "s1",
        name: "Alt",
        query: "alt",
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);
    const root = await mount(<Feed route={FEED} share={null} />);
    const nav = root.querySelector('[aria-label="Gespeicherte Suchen"]')!;
    vi.stubGlobal("confirm", () => false);
    await act(() => button(nav, "✕")!.click());
    await settle();
    expect(state.saved).toHaveLength(1);
    vi.stubGlobal("confirm", () => true);
    await act(() => button(nav, "✕")!.click());
    await settle();
    expect(state.saved).toHaveLength(0);
    expect(root.querySelector('[aria-label="Gespeicherte Suchen"]')).toBeNull();
  });
});

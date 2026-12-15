import { describe, expect, it } from "vitest";

import { looksLikeUrl } from "./api";
import { EMPTY_FILTERS, FEED, href, parseRoute } from "./app";
import { filterParams } from "./feed";

describe("routes", () => {
  it("parses feed, search, trash, item and token routes", () => {
    expect(parseRoute("")).toEqual(FEED);
    expect(parseRoute("#/?q=Tasche%20OR%20Keller&trashed=1&kind=url&tag=todo&from=2026-09-01&to=bad")).toEqual({
      name: "feed",
      query: "Tasche OR Keller",
      trashed: true,
      filters: { ...EMPTY_FILTERS, kind: "url", tag: "todo", from: "2026-09-01" },
    });
    expect(parseRoute("#/organize")).toEqual({ name: "organize" });
    expect(parseRoute("#/share?text=hi")).toEqual({
      name: "share",
      batch: null,
      payload: { url: [], title: [], text: ["hi"] },
    });
    const batch = "01a0de51-0fcc-7089-ae37-1a0e48153325";
    expect(parseRoute(`#/share?batch=${batch}`)).toEqual({
      name: "share",
      batch,
      payload: { url: [], title: [], text: [] },
    });
    expect(parseRoute("#/share?batch=../x")).toMatchObject({ name: "share", batch: null });
    expect(parseRoute("#/items/01a0de51-0fcc-7089-ae37-1a0e48153325")).toEqual({
      name: "item",
      id: "01a0de51-0fcc-7089-ae37-1a0e48153325",
    });
    expect(parseRoute("#/items/../etc")).toEqual(FEED);
    expect(parseRoute("#/tokens")).toEqual({ name: "tokens" });
  });

  it("round-trips through href", () => {
    for (const route of [
      FEED,
      { ...FEED, query: "a b&c", trashed: true },
      { ...FEED, filters: { kind: "image", tag: "Wohnung & Keller", collection: "Umzug 2026", from: "2026-01-01", to: "2026-12-31" } },
      { name: "item", id: "01a0de51-0fcc-7089-ae37-1a0e48153325" } as const,
      { name: "organize" } as const,
      { name: "tokens" } as const,
      { name: "share" as const, batch: null, payload: { url: ["https://example.org/?a=1&b"], title: ["T"], text: ["a&b", "c"] } },
      { name: "share" as const, batch: "01a0de51-0fcc-7089-ae37-1a0e48153325", payload: { url: [], title: [], text: [] } },
    ]) {
      expect(parseRoute(href(route))).toEqual(route);
    }
  });

  it("turns date filters into timezone-aware day boundaries", () => {
    const params = filterParams({ ...EMPTY_FILTERS, kind: "text", from: "2026-09-26", to: "2026-09-26" });
    expect(params["kind"]).toBe("text");
    expect(new Date(params["to"] ?? "").getTime() - new Date(params["from"] ?? "").getTime()).toBe(86_400_000);
    expect(filterParams(EMPTY_FILTERS)).toEqual({});
  });
});

describe("snapshot preview", () => {
  it("injects a no-network policy before the page's own head content", async () => {
    const { sandboxedDocument } = await import("./item");
    const doc = sandboxedDocument("<html><head><script src=x></script></head><body>hi</body></html>");
    expect(doc.indexOf("Content-Security-Policy")).toBeLessThan(doc.indexOf("<script"));
    expect(doc).toContain("default-src 'none'");
    // Archives (ADR-0043) carry their fonts and images as data: URIs, nothing else loads.
    expect(doc).toContain("img-src data:; font-src data:");
    expect(sandboxedDocument("no head").startsWith("<meta http-equiv")).toBe(true);
  });
});

describe("link capture", () => {
  it("recognizes bare URLs for link capture", () => {
    expect(looksLikeUrl(" https://example.org/x?y=1 ")).toBe(true);
    expect(looksLikeUrl("https://example.org/x\nmore")).toBe(false);
    expect(looksLikeUrl("see https://example.org")).toBe(false);
    expect(looksLikeUrl("ftp://example.org")).toBe(false);
  });
});

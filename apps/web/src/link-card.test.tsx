// @vitest-environment happy-dom
/// <reference types="node" />
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ItemDetail, LinkPreview } from "./api";
import { feedText, linkSite } from "./feed-text";
import { ItemView } from "./item";
import { ItemRow } from "./item-row";
import { titleSource } from "./link-card";
import { matchReasons } from "./match-reasons";
import { detail, hit, mount, stubFetch, summary, unmountAll } from "./test-ui";
import { FEED } from "./app";

const ID = "01a0de51-0fcc-7089-ae37-1a0e48153325";
const URL_ITEM = summary({
  id: ID,
  kind: "url",
  title: "Apfelkuchen",
  source_url: "https://www.example.org/kuchen",
  link_description: "Saftig, mit Zimt.",
  link_site: null,
});
const LINK: LinkPreview = {
  title: "Apfelkuchen",
  description: "Saftig, mit Zimt.",
  site_name: "Beispiel Blog",
  page_type: "article",
  canonical_url: "https://example.org/kuchen-kanonisch",
  author: "Kim Beispiel",
  published: "2026-11-30T08:00:00Z",
  origins: { title: "og:title" },
  fetched_at: "2026-12-01T10:00:00Z",
};

afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});

describe("link cards in the feed", () => {
  it("shows the page's description below the title and the site in the meta line", async () => {
    expect(feedText(URL_ITEM)).toEqual({ headline: "Apfelkuchen", details: ["Saftig, mit Zimt."] });
    // Without a site name the host stands in; other kinds have none.
    expect(linkSite(URL_ITEM)).toBe("example.org");
    expect(linkSite({ ...URL_ITEM, link_site: "Beispiel Blog" })).toBe("Beispiel Blog");
    expect(linkSite({ ...URL_ITEM, source_url: "kein url" })).toBeNull();
    expect(linkSite({ ...URL_ITEM, kind: "text" })).toBeNull();
    // A description equal to the title is not repeated.
    expect(feedText({ ...URL_ITEM, link_description: "Apfelkuchen" }).details).toEqual([]);
    // Text items never show a link description.
    expect(feedText({ ...URL_ITEM, kind: "text", link_description: "x" }).details).toEqual([]);

    const root = await mount(
      <ul>
        <ItemRow row={URL_ITEM} route={FEED} trashed={false} />
      </ul>,
    );
    expect(root.querySelector(".snippet")?.textContent).toBe("Saftig, mit Zimt.");
    expect(root.querySelector(".meta")?.textContent).toContain("Link · example.org");
  });

  it("names the fetched page's text as such in search results", () => {
    expect(matchReasons(["content"], 2, "url")).toBe("Gefunden in: Seitentext");
    expect(matchReasons(["title", "content"], 0.5, "text")).toBe("Teiltreffer in: Titel, Inhalt");
    const row = hit(URL_ITEM, { matched_fields: ["content"], rank: 2, snippet: "…Zimt…" });
    expect(feedText(row).details).toEqual(["…Zimt…"]);
  });
});

describe("the link card and the title's source in the item view", () => {
  function serve(item: ItemDetail) {
    return stubFetch((url) => {
      if (url.pathname === `/api/v1/items/${ID}`) return item;
      if (url.pathname.endsWith("/processing")) return [];
      if (url.pathname.endsWith("/links")) return { items: [], next_offset: null };
      return undefined;
    });
  }

  it("shows site, description, author, date and the canonical address as plain text", async () => {
    serve(
      detail(URL_ITEM, {
        content: URL_ITEM.source_url,
        link: { ...LINK, description: "<b>kein HTML</b>" },
        field_sources: { title: { source: "url_fetch", origin: "og:title", at: null, cleared: false } },
      }),
    );
    const root = await mount(<ItemView id={ID} />);
    const card = root.querySelector(".link-card")!;
    expect(card.querySelector("h2")?.textContent).toBe("Seite");
    expect(card.querySelector(".site")?.textContent).toBe("Beispiel Blog");
    expect(card.querySelector(".description")?.textContent).toBe("<b>kein HTML</b>");
    expect(card.querySelector("b")).toBeNull();
    expect(card.textContent).toContain("Kim Beispiel");
    const link = card.querySelector<HTMLAnchorElement>("a")!;
    expect(link.href).toBe("https://example.org/kuchen-kanonisch");
    expect(link.rel).toBe("noopener noreferrer");
    expect(card.querySelector("img")).toBeNull();

    const title = root.querySelector<HTMLInputElement>('input[aria-describedby="title-source"]');
    expect(title?.value).toBe("Apfelkuchen");
    expect(root.querySelector("#title-source")?.textContent).toBe("Aus der gespeicherten Seite (Open Graph).");
  });

  it("leaves out unsafe or missing parts and says when the user owns the title", async () => {
    serve(
      detail(URL_ITEM, {
        content: "https://example.org/kuchen-kanonisch",
        title: null,
        link: { ...LINK, site_name: null, description: null, author: null, published: "Herbst 2026" },
        field_sources: { title: { source: "user", origin: null, at: null, cleared: true } },
      }),
    );
    const root = await mount(<ItemView id={ID} />);
    const card = root.querySelector(".link-card")!;
    expect(card.querySelector(".site, .description")).toBeNull();
    expect(card.textContent).toContain("Herbst 2026");
    // The canonical address equals the saved one: no extra link.
    expect(card.querySelector("a")).toBeNull();
    expect(root.querySelector("#title-source")?.textContent).toContain("Von dir geleert");

    unmountAll();
    serve(
      detail(URL_ITEM, {
        link: {
          ...LINK,
          canonical_url: "javascript:alert(1)",
          site_name: null,
          description: null,
          author: null,
          published: null,
          fetched_at: null,
        },
      }),
    );
    const bare = await mount(<ItemView id={ID} />);
    expect(bare.querySelector(".link-card")).toBeNull();
    expect(bare.querySelector("#title-source")).toBeNull();
  });

  it("words every title source", () => {
    expect(titleSource(undefined)).toBeNull();
    expect(titleSource({ source: "user", origin: null, at: null, cleared: false })).toContain("Von dir gesetzt");
    expect(titleSource({ source: "url_fetch", origin: "html:title", at: null, cleared: false })).toBe(
      "Aus der gespeicherten Seite (Seitentitel).",
    );
    expect(titleSource({ source: "url_fetch", origin: "neu", at: null, cleared: false })).toBe(
      "Aus der gespeicherten Seite.",
    );
    expect(titleSource({ source: "ai", origin: null, at: null, cleared: false })).toBeNull();
  });
});

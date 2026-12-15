// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from "vitest";

import { FEED, href, parseRoute } from "./app";
import { ItemRow } from "./item-row";
import { ItemView } from "./item";
import { markParts, markWords } from "./page-view";
import { detail, hit, mount, stubFetch, summary, unmountAll } from "./test-ui";

const A = "01a0de51-0fcc-7089-ae37-1a0e48153325";

afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});

describe("page routes", () => {
  it("carry the page and the query, and ignore nonsense pages", () => {
    const route = { name: "item" as const, id: A, page: 3, query: "frist art:pdf" };
    expect(href(route)).toBe(`#/items/${A}?seite=3&q=frist+art%3Apdf`);
    expect(parseRoute(href(route))).toEqual(route);
    expect(parseRoute(`#/items/${A}?seite=0`)).toEqual({ name: "item", id: A });
    expect(parseRoute(`#/items/${A}?seite=abc`)).toEqual({ name: "item", id: A });
    expect(href({ name: "item", id: A })).toBe(`#/items/${A}`);
  });
});

describe("marking", () => {
  it("marks the positive words of the query, not filters or exclusions", () => {
    expect(markWords('frist "drei" -monate art:pdf OR x')).toEqual(["frist", "drei"]);
    expect(markParts("Frist: drei Monate, Frist", ["frist", "drei"])).toEqual([
      { text: "Frist", mark: true },
      { text: ": ", mark: false },
      { text: "drei", mark: true },
      { text: " Monate, ", mark: false },
      { text: "Frist", mark: true },
    ]);
    expect(markParts("a.b (c)", ["(c)"])).toEqual([
      { text: "a.b ", mark: false },
      { text: "(c)", mark: true },
    ]);
    expect(markParts("nichts", [])).toEqual([{ text: "nichts", mark: false }]);
  });
});

describe("search hits and the page view", () => {
  it("a PDF hit says its page and links to it", async () => {
    const row = hit(summary({ id: A, kind: "document", mime_type: "application/pdf", title: "Vertrag" }), {
      matched_fields: ["content"],
      page: 3,
    });
    const root = await mount(
      <ul>
        <ItemRow row={row} route={{ ...FEED, query: "frist" }} trashed={false} />
      </ul>,
    );
    expect(root.querySelector(".reasons")?.textContent).toContain("Seite 3");
    expect(root.querySelector("a.item")?.getAttribute("href")).toBe(`#/items/${A}?seite=3&q=frist`);
  });

  it("shows the page's text with marked words and links to its neighbours", async () => {
    const item = summary({ id: A, kind: "document", mime_type: "application/pdf", title: "Vertrag" });
    stubFetch((url) => {
      if (url.pathname === `/api/v1/items/${A}`) return detail(item, { extracted_text: "ganzer Text" });
      if (url.pathname === `/api/v1/items/${A}/processing`) return [];
      if (url.pathname === `/api/v1/items/${A}/links`) return { items: [], next_offset: null };
      if (url.pathname === `/api/v1/items/${A}/pages/2`) {
        return { page: 2, pages: 5, extracted_pages: 4, text: "Die Frist beträgt drei Monate." };
      }
      return undefined;
    });
    const root = await mount(<ItemView id={A} page={2} query="frist" />);
    const view = root.querySelector('[aria-label="Seite 2"]')!;
    expect(view.querySelector("h2")?.textContent).toBe("Seite 2 von 5");
    expect([...view.querySelectorAll("mark")].map((mark) => mark.textContent)).toEqual(["Frist"]);
    const links = [...view.querySelectorAll("a")].map((a) => a.getAttribute("href"));
    expect(links).toEqual([`#/items/${A}?seite=1&q=frist`, `#/items/${A}?seite=3&q=frist`, `#/items/${A}`]);
    expect(view.textContent).toContain("ersten 4 Seiten");
    // The whole text is not shown alongside the page.
    expect(root.textContent).not.toContain("ganzer Text");
  });

  it("says so when the page has no text", async () => {
    stubFetch((url) => {
      if (url.pathname === `/api/v1/items/${A}`) return detail(summary({ id: A, kind: "document" }));
      if (url.pathname === `/api/v1/items/${A}/processing`) return [];
      if (url.pathname === `/api/v1/items/${A}/links`) return { items: [], next_offset: null };
      return undefined;
    });
    const root = await mount(<ItemView id={A} page={9} query="" />);
    expect(root.textContent).toContain("Seite 9 hat keinen gespeicherten Text.");
  });
});

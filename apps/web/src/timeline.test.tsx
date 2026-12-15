// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from "vitest";

import { href, parseRoute } from "./app";
import { Nav, currentEntry } from "./nav";
import { TimelinePage, daysOf, isoDay, level } from "./timeline";
import { mount, stubFetch, summary, unmountAll } from "./test-ui";

const A = "01a0de51-0fcc-7089-ae37-1a0e48153325";

afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});

function server(thisDay: unknown = { date: "2026-12-15", years: [] }) {
  return stubFetch((url) => {
    if (url.pathname === "/api/v1/timeline") {
      const year = Number(url.searchParams.get("year") ?? "2026");
      return {
        year,
        time_zone: "Europe/Berlin",
        days:
          year === 2025
            ? [
                { date: "2025-01-01", count: 1 },
                { date: "2025-03-14", count: 4 },
              ]
            : [],
        years: [
          { year: 2025, count: 5 },
          { year: 2026, count: 0 },
        ],
      };
    }
    if (url.pathname === "/api/v1/timeline/on-this-day") return thisDay;
    return undefined;
  });
}

describe("timeline helpers", () => {
  it("routes with and without a year", () => {
    expect(parseRoute("#/zeitstrahl")).toEqual({ name: "timeline", year: null });
    expect(parseRoute("#/zeitstrahl?jahr=2025")).toEqual({ name: "timeline", year: 2025 });
    expect(parseRoute("#/zeitstrahl?jahr=abc")).toEqual({ name: "timeline", year: null });
    expect(href({ name: "timeline", year: 2025 })).toBe("#/zeitstrahl?jahr=2025");
    expect(currentEntry({ name: "timeline", year: null })).toBe("timeline");
  });

  it("lists every day of a year and shades relative to the busiest day", () => {
    expect(daysOf(2024)).toHaveLength(366);
    expect(daysOf(2025)).toHaveLength(365);
    expect(isoDay(daysOf(2025)[72]!)).toBe("2025-03-14");
    expect([0, 1, 2, 3, 4].map((count) => level(count, 4))).toEqual([0, 1, 2, 3, 4]);
    expect(level(1, 100)).toBe(1);
    expect(level(0, 0)).toBe(0);
  });

  it("has a menu entry", async () => {
    const root = await mount(<Nav route={{ name: "timeline", year: null }} user="atlas" onSignOut={() => undefined} />);
    const link = [...root.querySelectorAll("a")].find((a) => a.textContent === "Zeitstrahl")!;
    expect(link.getAttribute("href")).toBe("#/zeitstrahl");
    expect(link.getAttribute("aria-current")).toBe("page");
  });
});

describe("timeline page", () => {
  it("shows a heatmap whose days open the day as a search, and months", async () => {
    const calls = server();
    const root = await mount(<TimelinePage year={2025} />);
    expect(calls.some((call) => call.startsWith("GET /api/v1/timeline?") && call.includes("year=2025"))).toBe(true);
    const days = [...root.querySelectorAll<HTMLAnchorElement>(".heatmap a.day")];
    expect(days.map((day) => day.getAttribute("aria-label"))).toEqual([
      "1. Januar 2025: 1 Eintrag",
      "14. März 2025: 4 Einträge",
    ]);
    expect(days.map((day) => day.className)).toEqual(["day level-1", "day level-4"]);
    expect(parseRoute(days[1]!.getAttribute("href")!)).toMatchObject({ name: "feed", query: "am:2025-03-14" });
    // 1 January 2025 was a Wednesday: third row of the first week column.
    expect(days[0]!.style.gridRow).toBe("3");
    expect(root.querySelectorAll(".heatmap .day")).toHaveLength(365);
    const march = [...root.querySelectorAll<HTMLAnchorElement>(".months a")].find((a) => a.textContent === "März")!;
    expect(parseRoute(march.getAttribute("href")!)).toMatchObject({ query: "am:2025-03" });
    expect(root.querySelector(".year-nav h2")?.textContent).toContain("5 Einträge");
    expect(root.querySelector(".years")?.textContent).toContain("2026");
  });

  it("says when a year is empty", async () => {
    server();
    const root = await mount(<TimelinePage year={2026} />);
    expect(root.textContent).toContain("In diesem Jahr ist nichts eingesteckt.");
    expect(root.querySelector(".heatmap")).toBeNull();
  });

  it("shows this day in earlier years with a link to the whole day", async () => {
    server({
      date: "2026-12-15",
      years: [
        { year: 2025, date: "2025-12-15", items: [summary({ id: A, title: "Adventskalender" })], more: true },
        { year: 2023, date: "2023-12-15", items: [], more: false },
      ],
    });
    const root = await mount(<TimelinePage year={null} />);
    const section = root.querySelector('[aria-label="Heute vor einem Jahr"]')!;
    const headings = [...section.querySelectorAll("h3")].map((h) => h.textContent);
    expect(headings[0]).toContain("Heute vor einem Jahr");
    expect(headings[1]).toContain("Heute vor 3 Jahren");
    expect(section.textContent).toContain("Adventskalender");
    const all = [...section.querySelectorAll("a")].find((a) => a.textContent === "Alles von diesem Tag")!;
    expect(parseRoute(all.getAttribute("href")!)).toMatchObject({ query: "am:2025-12-15" });
  });

  it("says when nothing was captured on this day before", async () => {
    server();
    const root = await mount(<TimelinePage year={null} />);
    expect(root.textContent).toContain("An diesem Tag hast du in früheren Jahren nichts eingesteckt.");
  });
});

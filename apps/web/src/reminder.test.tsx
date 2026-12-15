// @vitest-environment happy-dom
/// <reference types="node" />
import { act } from "preact/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ItemSummary } from "./api";
import { FEED } from "./app";
import { Feed } from "./feed";
import { ItemView } from "./item";
import { dateReminder, reminderLabel, reminderTime } from "./reminder";
import { filterLabel } from "./search-tools";
import { detail, mount, settle, summary, unmountAll } from "./test-ui";

const A = "01a0de51-0fcc-7089-ae37-1a0e48153325";
const B = "01a0de51-0fcc-7089-ae37-1a0e48153326";
const PAST = "2026-01-01T08:00:00Z";
const FUTURE = "2099-03-01T08:00:00Z";

beforeEach(() => {
  location.hash = "#/";
});

afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});

/** A fake server that keeps reminder state and logs each request with its body. */
function server(items: ItemSummary[]) {
  const state = new Map(items.map((item) => [item.id, { ...item }]));
  const calls: string[] = [];
  vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "https://bag.test");
    const method = init?.method ?? "GET";
    calls.push(`${method} ${url.pathname}${url.search}${init?.body ? ` ${String(init.body)}` : ""}`);
    const json = (body: unknown, status = 200) =>
      new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    const reminder = /^\/api\/v1\/items\/([0-9a-f-]+)\/reminder$/.exec(url.pathname);
    if (reminder?.[1]) {
      const item = state.get(reminder[1])!;
      item.remind_at = method === "PUT" ? (JSON.parse(String(init?.body)) as { at: string }).at : null;
      return json(detail(item));
    }
    if (url.pathname === "/api/v1/reminders") {
      const due = [...state.values()].filter((item) => item.remind_at && item.remind_at <= new Date().toISOString());
      return json({ items: due, next_offset: null });
    }
    if (url.pathname === "/api/v1/items") return json({ items: [...state.values()], next_cursor: null });
    if (url.pathname === "/api/v1/tags" || url.pathname === "/api/v1/collections") return json([]);
    if (url.pathname === "/api/v1/searches") return json([]);
    const one = /^\/api\/v1\/items\/([0-9a-f-]+)$/.exec(url.pathname);
    if (one?.[1] && state.has(one[1])) return json(detail(state.get(one[1])!));
    if (/\/(processing|links)$/.test(url.pathname)) return json(url.pathname.endsWith("links") ? { items: [], next_offset: null } : []);
    return json({ detail: "Not found" }, 404);
  });
  return { calls, state };
}

const button = (root: ParentNode, text: string) =>
  [...root.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent?.trim() === text);

describe("reminder times", () => {
  const now = new Date(2027, 0, 31, 21, 30);

  it("points at a local morning", () => {
    expect(reminderTime("tomorrow", now)).toEqual(new Date(2027, 1, 1, 8));
    expect(reminderTime("week", now)).toEqual(new Date(2027, 1, 7, 8));
    expect(reminderTime("two-weeks", now)).toEqual(new Date(2027, 1, 14, 8));
  });

  it("keeps a month within the next month", () => {
    expect(reminderTime("month", now)).toEqual(new Date(2027, 1, 28, 8));
    expect(reminderTime("month", new Date(2027, 11, 15, 9))).toEqual(new Date(2028, 0, 15, 8));
  });

  it("reads only real dates", () => {
    expect(dateReminder("2027-03-01")).toEqual(new Date(2027, 2, 1, 8));
    expect(dateReminder("2027-02-30")).toBeNull();
    expect(dateReminder("morgen")).toBeNull();
    expect(dateReminder("")).toBeNull();
  });

  it("says due once the time has passed", () => {
    expect(reminderLabel(PAST)).toBe("fällig");
    expect(reminderLabel(FUTURE)).toBe("am 1. März 2099");
    expect(filterLabel({ name: "is", value: "due", negated: false, token: "ist:fällig" })).toBe("fällig");
  });
});

describe("item view", () => {
  it("sets, shows and finishes a reminder", async () => {
    const { calls, state } = server([summary({ id: A, title: "Stromvertrag" })]);
    const root = await mount(<ItemView id={A} />);
    expect(root.textContent).toContain("Erinnere mich an diesen Eintrag");
    expect(button(root, "Erledigt")).toBeUndefined();

    await act(() => button(root, "In 2 Wochen")!.click());
    await settle();
    const put = calls.find((call) => call.startsWith(`PUT /api/v1/items/${A}/reminder`))!;
    const sent = new Date((JSON.parse(put.slice(put.indexOf("{"))) as { at: string }).at);
    expect(sent.getHours()).toBe(8);
    expect(state.get(A)!.remind_at).not.toBeNull();
    expect(root.textContent).toMatch(/Erinnerung am/);

    const input = root.querySelector<HTMLInputElement>('.reminder-date input[type="date"]')!;
    await act(() => {
      input.value = "2099-03-01";
      input.dispatchEvent(new Event("input"));
    });
    await act(() => button(root, "Erinnern")!.click());
    await settle();
    expect(root.textContent).toContain("Erinnerung am 1. März 2099");

    await act(() => button(root, "Erledigt")!.click());
    await settle();
    expect(calls).toContain(`DELETE /api/v1/items/${A}/reminder`);
    expect(state.get(A)!.remind_at).toBeNull();
    expect(root.textContent).toContain("Wiedervorlage erledigt.");
  });
});

describe("feed", () => {
  it("lists due items on top with Erledigt and later", async () => {
    const { calls, state } = server([
      summary({ id: A, title: "Angebot vergleichen", remind_at: PAST }),
      summary({ id: B, title: "Reifen", remind_at: FUTURE }),
    ]);
    const root = await mount(<Feed route={FEED} share={null} />);
    const due = root.querySelector('section[aria-labelledby="due-heading"]')!;
    expect(due.textContent).toContain("Angebot vergleichen");
    expect(due.textContent).not.toContain("Reifen");
    // Feed rows show the reminder too.
    expect([...root.querySelectorAll(".meta .reminded")].map((el) => el.textContent?.trim())).toEqual([
      "⏰ fällig ·",
      "⏰ am 1. März 2099 ·",
    ]);

    await act(() => button(due, "In 1 Woche")!.click());
    await settle();
    expect(calls.some((call) => call.startsWith(`PUT /api/v1/items/${A}/reminder`))).toBe(true);
    expect(state.get(A)!.remind_at! > new Date().toISOString()).toBe(true);
    expect(due.textContent).toContain("Verschoben: am");
    expect(due.querySelector("li")).toBeNull();
  });

  it("shows nothing when nothing is due, and not while searching", async () => {
    const { calls } = server([summary({ id: A, title: "Ohne" })]);
    const root = await mount(<Feed route={FEED} share={null} />);
    expect(root.querySelector('section[aria-labelledby="due-heading"]')).toBeNull();
    expect(calls).toContain("GET /api/v1/reminders?due=true&limit=20");
    calls.length = 0;
    await mount(<Feed route={{ ...FEED, query: "x" }} share={null} />);
    expect(calls.some((call) => call.includes("/reminders"))).toBe(false);
  });
});

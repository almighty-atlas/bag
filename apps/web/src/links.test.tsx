// @vitest-environment happy-dom
/// <reference types="node" />
import { act } from "preact/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ItemSummary } from "./api";
import { ItemLinks } from "./links";
import { hit, mount, settle, summary, unmountAll } from "./test-ui";

const A = "01a0de51-0fcc-7089-ae37-1a0e48153325";
const B = "01a0de51-0fcc-7089-ae37-1a0e48153326";
const C = "01a0de51-0fcc-7089-ae37-1a0e48153327";
const D = "01a0de51-0fcc-7089-ae37-1a0e48153328";

afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});

/** A fake server that keeps links as unordered pairs, like the API (ADR-0030). */
function server(items: ItemSummary[], links: [string, string][] = [], fail: Set<string> = new Set()) {
  const byId = new Map(items.map((item) => [item.id, item]));
  const pairs = new Map(links.map(([x, y]) => [[x, y].sort().join(), "2026-12-01T10:00:00Z"]));
  const calls: string[] = [];
  vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "https://bag.test");
    const method = init?.method ?? "GET";
    calls.push(`${method} ${url.pathname}${url.search}`);
    const json = (body: unknown, status = 200) =>
      new Response(status === 204 ? null : JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    const one = /^\/api\/v1\/items\/([0-9a-f-]+)\/links\/([0-9a-f-]+)$/.exec(url.pathname);
    if (one?.[1] && one[2]) {
      if (fail.has(one[2])) return json({ detail: "kaputt" }, 503);
      const key = [one[1], one[2]].sort().join();
      if (method === "DELETE") {
        pairs.delete(key);
        return json(null, 204);
      }
      const created = !pairs.has(key);
      if (created) pairs.set(key, new Date().toISOString());
      return json({ ...byId.get(one[2]), linked_at: pairs.get(key) }, created ? 201 : 200);
    }
    const list = /^\/api\/v1\/items\/([0-9a-f-]+)\/links$/.exec(url.pathname);
    if (list?.[1]) {
      const own = list[1];
      const rows = [...pairs.entries()]
        .filter(([key]) => key.split(",").includes(own))
        .map(([key, at]) => ({ ...byId.get(key.split(",").find((x) => x !== own)!)!, linked_at: at }))
        .sort((x, y) => y.linked_at.localeCompare(x.linked_at));
      return json({ items: rows, next_offset: null });
    }
    if (url.pathname === "/api/v1/search") {
      const q = url.searchParams.get("q") ?? "";
      return json({
        results: items.filter((item) => (item.title ?? "").toLowerCase().includes(q.toLowerCase())).map((x) => hit(x)),
        next_offset: null,
      });
    }
    return json({ detail: "Not found" }, 404);
  });
  return { calls, pairs };
}

const ITEMS = [
  summary({ id: A, title: "Rezept Apfelkuchen" }),
  summary({ id: B, title: "Rezept Birnenkuchen" }),
  summary({ id: C, title: "Rezept Quiche", kind: "url" }),
  summary({ id: D, title: "Einkaufsliste" }),
];

const button = (root: ParentNode, text: string) =>
  [...root.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent?.trim() === text);

async function click(element: HTMLElement | undefined | null) {
  expect(element).toBeTruthy();
  await act(() => element!.click());
  await settle();
}

async function searchFor(root: HTMLElement, q: string) {
  const box = root.querySelector<HTMLInputElement>('.link-picker input[type="search"]')!;
  await act(() => {
    box.value = q;
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(() => {
    box.form!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
  await settle();
}

const titles = (root: ParentNode) => [...root.querySelectorAll(".link-list li .title")].map((node) => node.textContent);

describe("linked items in the item view", () => {
  it("lists linked items from either side, unlinks with undo and never touches the items", async () => {
    const { calls, pairs } = server(ITEMS, [[B, A]]);
    const root = await mount(<ItemLinks id={A} />);
    expect(titles(root)).toEqual(["Rezept Birnenkuchen"]);
    expect(root.querySelector<HTMLAnchorElement>(".link-list a")?.getAttribute("href")).toBe(`#/items/${B}`);

    const loosen = root.querySelector<HTMLButtonElement>(".link-list button")!;
    expect(loosen.getAttribute("aria-label")).toBe("Verknüpfung mit „Rezept Birnenkuchen“ lösen");
    await click(loosen);
    expect(calls).toContain(`DELETE /api/v1/items/${A}/links/${B}`);
    expect(titles(root)).toEqual([]);
    expect(root.querySelector(".notice.success")?.textContent).toContain("Beide Einträge bleiben erhalten");
    expect(pairs.size).toBe(0);

    await click(button(root, "Rückgängig"));
    expect(calls).toContain(`PUT /api/v1/items/${A}/links/${B}`);
    expect(titles(root)).toEqual(["Rezept Birnenkuchen"]);
    expect(root.querySelector(".notice.success")).toBeNull();
    expect(calls.filter((call) => !call.includes("/links"))).toEqual([]);
  });

  it("keeps the row and says so when unlinking fails", async () => {
    server(ITEMS, [[A, B]], new Set([B]));
    const root = await mount(<ItemLinks id={A} />);
    await click(root.querySelector<HTMLButtonElement>(".link-list button"));
    expect(titles(root)).toEqual(["Rezept Birnenkuchen"]);
    expect(root.querySelector(".notice.error")?.textContent).toContain("Nicht gelöst");
  });
});

describe("the link search panel", () => {
  it("searches, links several items at once and marks those already linked", async () => {
    const { calls } = server(ITEMS, [[A, B]]);
    const root = await mount(<ItemLinks id={A} />);
    await click(button(root, "Verknüpfen…"));
    const box = root.querySelector<HTMLInputElement>('.link-picker input[type="search"]');
    expect(document.activeElement).toBe(box);
    expect(root.querySelector(".link-picker label")?.textContent).toContain("Einträge suchen");

    await searchFor(root, "rezept");
    const options = [...root.querySelectorAll<HTMLLabelElement>(".picker-results label")];
    // The item itself is never offered; an existing link shows ticked and disabled.
    expect(options.map((label) => label.querySelector(".title")?.textContent)).toEqual([
      "Rezept Birnenkuchen",
      "Rezept Quiche",
    ]);
    const [linked, quiche] = options.map((label) => label.querySelector<HTMLInputElement>("input")!);
    expect(linked!.checked && linked!.disabled).toBe(true);
    expect(options[0]!.textContent).toContain("bereits verknüpft");
    expect(button(root, "Verknüpfen")?.disabled).toBe(true);

    await act(() => quiche!.click());
    await searchFor(root, "einkauf");
    await act(() => root.querySelector<HTMLInputElement>(".picker-results input")!.click());
    await click(button(root, "2 verknüpfen"));
    expect(calls).toContain(`PUT /api/v1/items/${A}/links/${C}`);
    expect(calls).toContain(`PUT /api/v1/items/${A}/links/${D}`);
    expect(titles(root).sort()).toEqual(["Einkaufsliste", "Rezept Birnenkuchen", "Rezept Quiche"]);
    expect(root.querySelector(".link-picker .notice.success")?.textContent).toContain("2 verknüpft");
  });

  it("keeps a failed item ticked for another try", async () => {
    const fail = new Set([C]);
    server(ITEMS, [], fail);
    const root = await mount(<ItemLinks id={A} />);
    await click(button(root, "Verknüpfen…"));
    await searchFor(root, "rezept");
    for (const input of root.querySelectorAll<HTMLInputElement>(".picker-results input")) {
      await act(() => input.click());
    }
    await click(button(root, "2 verknüpfen"));
    expect(titles(root)).toEqual(["Rezept Birnenkuchen"]);
    const error = root.querySelector(".link-picker .notice.error")?.textContent ?? "";
    expect(error).toContain("1 verknüpft");
    expect(error).toContain("Nicht verknüpft: Rezept Quiche");
    expect(button(root, "1 verknüpfen")).toBeTruthy();

    fail.clear();
    await click(button(root, "1 verknüpfen"));
    expect(titles(root).sort()).toEqual(["Rezept Birnenkuchen", "Rezept Quiche"]);
  });

  it("closes with Escape and returns focus to its button", async () => {
    server(ITEMS);
    const root = await mount(<ItemLinks id={A} />);
    await click(button(root, "Verknüpfen…"));
    // Focus may be anywhere, even on the page body after a button was disabled.
    (document.activeElement as HTMLElement | null)?.blur();
    await act(() => {
      document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    });
    await act(() => new Promise((resolve) => requestAnimationFrame(() => resolve(undefined))));
    expect(root.querySelector(".link-picker")).toBeNull();
    expect(document.activeElement).toBe(button(root, "Verknüpfen…"));
  });
});

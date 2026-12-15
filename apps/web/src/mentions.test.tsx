// @vitest-environment happy-dom
/// <reference types="node" />
import { act } from "preact/test-utils";
import { useRef, useState } from "preact/hooks";
import { afterEach, describe, expect, it, vi } from "vitest";

import { feedText } from "./feed-text";
import { ItemView } from "./item";
import { mentionParts, plainMentions } from "./mention-text";
import { MentionSuggest, insertMention, mentionToken, openMention } from "./mentions";
import { detail, mount, settle, stubFetch, summary, unmountAll } from "./test-ui";

const A = "01a0de51-0fcc-7089-ae37-1a0e48153325";
const B = "01a0de51-0fcc-7089-ae37-1a0e48153326";
const C = "01a0de51-0fcc-7089-ae37-1a0e48153327";

afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("mention text", () => {
  it("splits, labels and flattens mentions", () => {
    const text = `Siehe [[${A}|Angebot]] und [[${B.toUpperCase()}]].`;
    expect(mentionParts(text)).toEqual([
      "Siehe ",
      { id: A, label: "Angebot" },
      " und ",
      { id: B, label: "Eintrag" },
      ".",
    ]);
    expect(plainMentions(text)).toBe("Siehe Angebot und Eintrag.");
    expect(plainMentions("[[Notiz]] bleibt")).toBe("[[Notiz]] bleibt");
  });

  it("shows labels on feed cards", () => {
    const item = summary({ id: C, kind: "text", excerpt: `Vergleich mit [[${A}|Stadtwerke]]`, user_note: `zu [[${B}|Vertrag]]` });
    expect(feedText(item)).toEqual({ headline: "Vergleich mit Stadtwerke", details: ["zu Vertrag"] });
  });

  it("finds a started mention before the caret and inserts a token", () => {
    expect(openMention("Siehe [[ang", 11)).toEqual({ start: 6, query: "ang" });
    expect(openMention("Siehe [[", 8)).toEqual({ start: 6, query: "" });
    expect(openMention(`fertig [[${A}]] weiter`, 54)).toBeNull();
    expect(openMention("[[zwei\nZeilen", 13)).toBeNull();
    expect(openMention("kein Verweis", 5)).toBeNull();
    const token = mentionToken(summary({ id: A, title: "Tarif [neu] | 2027" }));
    expect(token).toBe(`[[${A}|Tarif neu 2027]]`);
    expect(insertMention("Siehe [[ta danach", 6, 10, token)).toEqual({
      value: `Siehe ${token} danach`,
      caret: 6 + token.length,
    });
  });
});

function Field() {
  const [value, setValue] = useState("");
  const field = useRef<HTMLTextAreaElement>(null);
  return (
    <>
      <textarea ref={field} value={value} onInput={(e) => setValue((e.target as HTMLTextAreaElement).value)} />
      <MentionSuggest field={field} value={value} onChange={setValue} />
    </>
  );
}

async function type(field: HTMLTextAreaElement, value: string) {
  await act(() => {
    field.value = value;
    field.setSelectionRange(value.length, value.length);
    field.dispatchEvent(new Event("input"));
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 200));
  });
  await settle();
}

const key = async (field: HTMLElement, name: string) =>
  act(() => {
    field.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true }));
  });

describe("suggestions", () => {
  it("lists recent items after [[, searches with more letters and inserts by keyboard", async () => {
    const calls = stubFetch((url) => {
      if (url.pathname === "/api/v1/items") return { items: [summary({ id: A, title: "Neuestes" })], next_cursor: null };
      if (url.pathname === "/api/v1/search")
        return {
          results: [summary({ id: A, title: "Angebot" }), summary({ id: B, title: "Angebot alt" })],
          next_offset: null,
        };
      return undefined;
    });
    const root = await mount(<Field />);
    const field = root.querySelector("textarea")!;
    await type(field, "Notiz [[");
    expect(root.querySelector('[role="listbox"]')?.textContent).toContain("Neuestes");
    expect(field.getAttribute("aria-expanded")).toBe("true");

    await type(field, "Notiz [[ange");
    expect(calls.some((call) => call.startsWith("GET /api/v1/search?q=ange"))).toBe(true);
    const options = [...root.querySelectorAll('[role="option"]')];
    expect(options.map((o) => o.textContent)).toEqual(["Angebot · Text", "Angebot alt · Text"]);
    await key(field, "ArrowDown");
    expect(field.getAttribute("aria-activedescendant")).toBe(options[1]!.id);
    await key(field, "Enter");
    await settle();
    expect(field.value).toBe(`Notiz [[${B}|Angebot alt]]`);
    expect(root.querySelector('[role="listbox"]')).toBeNull();
    expect(field.getAttribute("aria-expanded")).toBe("false");
  });

  it("closes with Escape and never opens without [[", async () => {
    stubFetch((url) =>
      url.pathname === "/api/v1/items" ? { items: [summary({ id: A, title: "Eins" })], next_cursor: null } : undefined,
    );
    const root = await mount(<Field />);
    const field = root.querySelector("textarea")!;
    await type(field, "nur Text");
    expect(root.querySelector('[role="listbox"]')).toBeNull();
    await type(field, "[[");
    expect(root.querySelector('[role="listbox"]')).not.toBeNull();
    await key(field, "Escape");
    expect(root.querySelector('[role="listbox"]')).toBeNull();
    expect(field.value).toBe("[[");
  });
});

describe("item view", () => {
  it("shows mentions in the text as links and lists where the item is mentioned", async () => {
    const item = summary({ id: A, kind: "text", title: null });
    stubFetch((url) => {
      if (url.pathname === `/api/v1/items/${A}`) return detail(item, { content: `Siehe [[${B}|Vertrag]].` });
      if (url.pathname === `/api/v1/items/${A}/mentioned-in`)
        return { items: [{ ...summary({ id: C, title: "Kündigung" }), linked_at: "2026-12-15T10:00:00Z" }], next_offset: null };
      if (url.pathname.endsWith("/links")) return { items: [], next_offset: null };
      if (url.pathname.endsWith("/processing")) return [];
      return undefined;
    });
    const root = await mount(<ItemView id={A} />);
    const mention = root.querySelector<HTMLAnchorElement>("pre.original a.mention")!;
    expect(mention.textContent).toBe("Vertrag");
    expect(mention.getAttribute("href")).toBe(`#/items/${B}`);
    expect(root.querySelector("pre.original")?.textContent).toBe("Siehe Vertrag.");
    const section = root.querySelector('section[aria-labelledby="mentioned-heading"]')!;
    expect(section.textContent).toContain("Erwähnt in");
    expect(section.querySelector("a")?.getAttribute("href")).toBe(`#/items/${C}`);
  });
});

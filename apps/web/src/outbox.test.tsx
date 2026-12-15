// @vitest-environment happy-dom
/// <reference types="node" />
import { act } from "preact/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "./api";
import { FEED } from "./app";
import { Feed, SIGNED_OUT, WAITING } from "./feed";
import { OUTBOX_SAVED_EVENT, QUICK_RETRY_MS, RESEND_MS, describeEntry, drop, entries, flush, send, startSender, stash } from "./outbox";
import { OUTBOX_DISCARD_CONFIRMATION } from "./pending";
import { SHARE_CACHE, listBatches, type BatchSenders } from "./share-store";
import { FakeCaches, FakeServer, startWorker } from "./test-support";
import { mount, settle, unmountAll } from "./test-ui";

function setup() {
  const caches = new FakeCaches();
  vi.stubGlobal("caches", caches);
  return { caches, server: new FakeServer() };
}

afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});

function senders(server: FakeServer): BatchSenders {
  return {
    text: (content, note, key) => server.capture(["text", content, note], key),
    url: (url, note, key) => server.capture(["url", url, note], key),
    file: async (file, note, key) => server.capture([file.name, await file.text(), note], key),
  };
}

describe("outbox store", () => {
  it("keeps a form save until the server confirms it, then removes it", async () => {
    const { caches, server } = setup();
    const batch = await stash("  Gedanke\n", "Notiz");
    expect(batch?.form).toEqual({ content: "  Gedanke\n", note: "Notiz" });
    expect(await entries()).toHaveLength(1);
    await send(batch!, senders(server));
    // The text exactly as typed, not trimmed.
    expect(server.items).toEqual([["text", "  Gedanke\n", "Notiz"]]);
    expect(caches.paths(SHARE_CACHE)).toEqual([]);
  });

  it("sends a link as URL capture", async () => {
    const { server } = setup();
    await send((await stash("https://example.org/a", null))!, senders(server));
    expect(server.items).toEqual([["url", "https://example.org/a", null]]);
  });

  it("waits offline and a later flush replays the same key, so a lost answer creates no duplicate", async () => {
    const { caches, server } = setup();
    const batch = (await stash("einmal", null))!;
    server.next("lost");
    await expect(send(batch, senders(server))).rejects.toThrow(TypeError);
    expect(await entries()).toHaveLength(1);
    server.next("offline");
    expect(await flush(senders(server))).toEqual({ saved: 0, waiting: 1 });
    expect(await flush(senders(server))).toEqual({ saved: 1, waiting: 0 });
    expect(server.items).toEqual([["text", "einmal", null]]);
    expect(new Set(server.requests).size).toBe(1);
    expect(caches.paths(SHARE_CACHE)).toEqual([]);
  });

  it("sends oldest first and stops at the first unanswered request", async () => {
    const { server } = setup();
    await stash("erste", null);
    await new Promise((resolve) => setTimeout(resolve, 2));
    await stash("zweite", null);
    server.next("offline");
    expect(await flush(senders(server))).toEqual({ saved: 0, waiting: 2 });
    expect(server.requests).toHaveLength(1);
    expect(await flush(senders(server))).toEqual({ saved: 2, waiting: 0 });
    expect(server.items).toEqual([
      ["text", "erste", null],
      ["text", "zweite", null],
    ]);
  });

  it("records a refusal, does not resend it and keeps it until discarded", async () => {
    const { caches, server } = setup();
    const bad = (await stash("zu groß", null))!;
    await stash("gut", null);
    const refusing: BatchSenders = {
      ...senders(server),
      text: (content, note, key) =>
        content === "zu groß" ? Promise.reject(new ApiError(413, "Request too large")) : server.capture(["text", content, note], key),
    };
    expect(await flush(refusing)).toEqual({ saved: 1, waiting: 0 });
    const [entry] = await entries();
    expect(entry).toMatchObject({ refusal: "Request too large" });
    expect(await flush(refusing)).toEqual({ saved: 0, waiting: 0 });
    expect(server.items).toEqual([["text", "gut", null]]);
    await drop(bad);
    expect(caches.paths(SHARE_CACHE)).toEqual([]);
  });

  it("treats a 401 as waiting for a login, not as a refusal", async () => {
    const { server } = setup();
    await stash("später", null);
    const signedOut: BatchSenders = { ...senders(server), text: () => Promise.reject(new ApiError(401, "Not authenticated")) };
    expect(await flush(signedOut)).toEqual({ saved: 0, waiting: 1 });
    expect((await entries())[0]?.refusal).toBeNull();
  });

  it("stores a picked file and sends its bytes later", async () => {
    const { server } = setup();
    const batch = (await stash("", "zum Bild", new File(["bytes"], "bild.png", { type: "image/png" })))!;
    expect(describeEntry(batch)).toBe("bild.png");
    server.next("offline");
    await expect(send(batch, senders(server))).rejects.toThrow();
    await flush(senders(server));
    expect(server.items).toEqual([["bild.png", "bytes", "zum Bild"]]);
  });

  it("never sends a pending share on its own; shares wait for the user", async () => {
    const { caches, server } = setup();
    await startWorker(caches).post([["text", "geteilt"]]);
    expect(await flush(senders(server))).toEqual({ saved: 0, waiting: 0 });
    expect(server.items).toEqual([]);
    expect(await listBatches()).toHaveLength(1);
  });

  it("falls back to a direct send when storing fails", async () => {
    const { caches } = setup();
    caches.failPut = () => true;
    expect(await stash("x", null)).toBeNull();
    expect(caches.paths(SHARE_CACHE)).toEqual([]);
  });
});

describe("background sender", () => {
  it("sends at start, when the browser comes back online and on a timer, and announces saves", async () => {
    const { server } = setup();
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const saved = vi.fn();
    addEventListener(OUTBOX_SAVED_EVENT, saved);
    try {
      server.next("offline");
      await stash("eins", null);
      const stop = startSender(senders(server));
      await vi.waitFor(() => expect(server.requests).toHaveLength(1));
      await vi.waitFor(async () => expect(await entries()).toHaveLength(1));

      dispatchEvent(new Event("online"));
      await vi.waitFor(() => expect(server.items).toHaveLength(1));
      await vi.waitFor(() => expect(saved).toHaveBeenCalledTimes(1));

      server.next("offline");
      await stash("zwei", null);
      vi.advanceTimersByTime(RESEND_MS);
      await vi.waitFor(() => expect(server.requests).toHaveLength(3));
      vi.advanceTimersByTime(RESEND_MS);
      await vi.waitFor(() => expect(server.items).toHaveLength(2));

      stop();
      await stash("drei", null);
      dispatchEvent(new Event("online"));
      vi.advanceTimersByTime(RESEND_MS);
      await new Promise((resolve) => setTimeout(resolve, 20));
      expect(server.items).toHaveLength(2);
    } finally {
      removeEventListener(OUTBOX_SAVED_EVENT, saved);
      vi.useRealTimers();
    }
  });
});

describe("quick retries", () => {
  const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

  it("retries a failed send a few times quickly, then only on the interval", async () => {
    const { server } = setup();
    for (let i = 0; i < 6; i += 1) server.next("offline");
    await stash("später", null);
    const stop = startSender(senders(server), [20, 20, 20]);
    try {
      await vi.waitFor(() => expect(server.requests).toHaveLength(4));
      // Three quick retries and no fourth: the next try is the regular interval.
      await sleep(150);
      expect(server.requests).toHaveLength(4);
      expect(QUICK_RETRY_MS).toEqual([2_000, 5_000, 10_000]);
    } finally {
      stop();
    }
  });

  it("stops retrying once the entry is sent, and after cleanup", async () => {
    const { server } = setup();
    server.next("offline");
    await stash("gleich", null);
    const stop = startSender(senders(server), [20, 20, 20]);
    await vi.waitFor(() => expect(server.items).toHaveLength(1));
    await sleep(100);
    expect(server.requests).toHaveLength(2);

    server.next("offline");
    await stash("danach", null);
    dispatchEvent(new Event("online"));
    // Stopped while that send is still failing: no retry may follow it.
    stop();
    await vi.waitFor(() => expect(server.requests).toHaveLength(3));
    await sleep(100);
    expect(server.requests).toHaveLength(3);
    expect(server.items).toHaveLength(1);
  });
});

describe("capture form with the outbox", () => {
  /** Fetch: the feed lists nothing; captures fail while `online` is false. */
  function api(state: { online: boolean; stored: unknown[] }) {
    vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "https://bag.test");
      const json = (body: unknown, status = 200) =>
        new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
      if (url.pathname.startsWith("/api/v1/capture/")) {
        if (!state.online) throw new TypeError("Failed to fetch");
        state.stored.push(init?.body instanceof FormData ? "file" : JSON.parse(String(init?.body)));
        return json({ id: "01a0de51-0fcc-7089-ae37-1a0e48153325", status: "stored", processing_status: "pending", duplicate_of: null }, 201);
      }
      if (url.pathname === "/api/v1/items") return json({ items: [], next_cursor: null });
      return json([]);
    });
  }

  it("clears the form offline, counts the waiting capture and sends it on request", async () => {
    setup();
    const state = { online: false, stored: [] as unknown[] };
    api(state);
    const page = await mount(<Feed route={FEED} share={null} />);
    const text = page.querySelector<HTMLTextAreaElement>('textarea[aria-label="Text, Link oder Gedanken"]')!;
    await act(() => {
      text.value = "Idee im Funkloch";
      text.dispatchEvent(new Event("input"));
    });
    await act(() => {
      page.querySelector("form.capture")!.dispatchEvent(new Event("submit", { cancelable: true }));
    });
    await settle();

    expect(text.value).toBe("");
    expect(page.textContent).toContain(WAITING);
    expect(page.querySelector('[aria-label="Ausgangskorb"]')?.textContent).toContain("1 wartet auf Verbindung");
    expect(page.textContent).toContain("Idee im Funkloch");

    state.online = true;
    const sendNow = [...page.querySelectorAll("button")].find((button) => button.textContent === "Jetzt senden")!;
    await act(() => sendNow.click());
    await settle();
    expect(state.stored).toMatchObject([{ content: "Idee im Funkloch", source: "web" }]);
    expect(page.querySelector('[aria-label="Ausgangskorb"]')).toBeNull();
  });

  it("asks before discarding a waiting capture", async () => {
    setup();
    api({ online: false, stored: [] });
    await stash("bleibt", null);
    const page = await mount(<Feed route={FEED} share={null} />);
    const confirm = vi.fn(() => false);
    vi.stubGlobal("confirm", confirm);
    const discard = [...page.querySelectorAll('[aria-label="Ausgangskorb"] button')].find(
      (button) => button.textContent === "Verwerfen",
    )!;
    await act(() => (discard as HTMLButtonElement).click());
    await settle();
    expect(confirm).toHaveBeenCalledWith(OUTBOX_DISCARD_CONFIRMATION);
    expect(await entries()).toHaveLength(1);
  });

  it("keeps the text in the form when the server refuses it", async () => {
    setup();
    vi.stubGlobal("fetch", async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "https://bag.test");
      if (url.pathname === "/api/v1/capture/text") {
        return new Response(JSON.stringify({ detail: "Invalid request" }), { status: 422 });
      }
      return new Response(JSON.stringify(url.pathname === "/api/v1/items" ? { items: [], next_cursor: null } : []));
    });
    const page = await mount(<Feed route={FEED} share={null} />);
    const text = page.querySelector<HTMLTextAreaElement>('textarea[aria-label="Text, Link oder Gedanken"]')!;
    await act(() => {
      text.value = "abgelehnt";
      text.dispatchEvent(new Event("input"));
    });
    await act(() => {
      page.querySelector("form.capture")!.dispatchEvent(new Event("submit", { cancelable: true }));
    });
    await settle();
    expect(text.value).toBe("abgelehnt");
    expect(page.textContent).toContain("Nicht gespeichert: Invalid request.");
    expect(await entries()).toEqual([]);
  });

  it("keeps a capture in the outbox and says so when the sign-in expired", async () => {
    setup();
    vi.stubGlobal("fetch", async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "https://bag.test");
      if (url.pathname === "/api/v1/capture/text") {
        return new Response(JSON.stringify({ detail: "Not authenticated" }), { status: 401 });
      }
      return new Response(JSON.stringify(url.pathname === "/api/v1/items" ? { items: [], next_cursor: null } : []));
    });
    const page = await mount(<Feed route={FEED} share={null} />);
    const text = page.querySelector<HTMLTextAreaElement>('textarea[aria-label="Text, Link oder Gedanken"]')!;
    await act(() => {
      text.value = "nach dem Abmelden";
      text.dispatchEvent(new Event("input"));
    });
    await act(() => {
      page.querySelector("form.capture")!.dispatchEvent(new Event("submit", { cancelable: true }));
    });
    await settle();
    expect(page.querySelector(".notice.error")?.textContent).toContain(SIGNED_OUT);
    expect((await entries()).map((entry) => entry.batch.form?.content)).toEqual(["nach dem Abmelden"]);
  });
});

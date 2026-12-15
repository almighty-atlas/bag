import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { Bag, BagError, execute, imageName, normalizeUrl, originPattern, planFromMenu, planFromTab, quoteNote, type Fetch } from "./bag.js";

interface Call {
  url: string;
  method: string;
  headers: Headers;
  body: unknown;
  credentials: RequestCredentials | undefined;
}

/** A fake server: records requests and answers from a script, then with fresh IDs. */
function server(script: (number | "down")[] = []) {
  const calls: Call[] = [];
  let next = 0;
  const fetcher: Fetch = async (url, init) => {
    const headers = new Headers(init.headers);
    const body = init.body instanceof FormData ? init.body : init.body ? JSON.parse(String(init.body)) : null;
    calls.push({ url, method: init.method ?? "GET", headers, body, credentials: init.credentials });
    const step = script.shift() ?? 201;
    if (step === "down") throw new TypeError("Failed to fetch");
    if (step >= 400) return new Response(JSON.stringify({ detail: `kaputt ${step}` }), { status: step });
    next += 1;
    return new Response(JSON.stringify({ id: `id-${next}`, duplicate_of: null }), { status: step });
  };
  return { calls, fetcher };
}

const settings = { url: "https://bag.example.org", token: "bag_secret" };
const noWait = { wait: async () => undefined };

describe("requests", () => {
  it("sends a capture with the token, source and Idempotency-Key, without cookies", async () => {
    const { calls, fetcher } = server();
    await new Bag(settings, fetcher, { ...noWait, newKey: () => "key-1" }).captureText("Hallo", "Notiz");
    const [call] = calls;
    assert.equal(call?.url, "https://bag.example.org/api/v1/capture/text");
    assert.equal(call?.method, "POST");
    assert.equal(call?.headers.get("Authorization"), "Bearer bag_secret");
    assert.equal(call?.headers.get("Idempotency-Key"), "key-1");
    assert.equal(call?.credentials, "omit");
    assert.deepEqual(call?.body, { content: "Hallo", user_note: "Notiz", source: "extension" });
  });

  it("sends a file as form data with metadata", async () => {
    const { calls, fetcher } = server();
    await new Bag(settings, fetcher, noWait).captureFile(new Blob(["png"], { type: "image/png" }), "bild.png", null);
    const form = calls[0]?.body as FormData;
    assert.equal((form.get("file") as File).name, "bild.png");
    assert.deepEqual(JSON.parse(String(form.get("metadata"))), { user_note: null, source: "extension" });
  });

  it("retries network errors and 5xx with the same key, then succeeds", async () => {
    const { calls, fetcher } = server(["down", 503, 201]);
    const waits: number[] = [];
    const bag = new Bag(settings, fetcher, { wait: async (ms) => void waits.push(ms) });
    const saved = await bag.captureUrl("https://example.org", null);
    assert.equal(saved.id, "id-1");
    assert.equal(new Set(calls.map((call) => call.headers.get("Idempotency-Key"))).size, 1);
    assert.deepEqual(waits, [1000, 2000]);
  });

  it("gives up after three retries and never retries a refusal", async () => {
    const down = server(["down", "down", "down", "down"]);
    await assert.rejects(new Bag(settings, down.fetcher, noWait).captureText("x", null), (error: BagError) => error.status === 0);
    assert.equal(down.calls.length, 4);
    const refused = server([422]);
    await assert.rejects(new Bag(settings, refused.fetcher, noWait).captureText("x", null), /kaputt 422/);
    assert.equal(refused.calls.length, 1);
  });
});

describe("plans", () => {
  const tab = { url: "https://example.org/artikel", title: "Ein Artikel" };

  it("turns each menu entry into its capture", () => {
    assert.deepEqual(planFromMenu({ menuItemId: "bag-page", pageUrl: tab.url }, tab), { kind: "page", url: tab.url, title: "Ein Artikel" });
    assert.deepEqual(planFromMenu({ menuItemId: "bag-selection", selectionText: "Zitat", pageUrl: tab.url }, tab), {
      kind: "selection",
      text: "Zitat",
      page: tab.url,
      title: "Ein Artikel",
    });
    assert.equal(planFromMenu({ menuItemId: "bag-link", linkUrl: "javascript:alert(1)" }, tab), null);
    assert.equal(planFromMenu({ menuItemId: "bag-image", srcUrl: "data:image/png;base64,AA" }, tab), null);
    assert.equal(planFromMenu({ menuItemId: "bag-page", pageUrl: "chrome://settings" }, tab), null);
  });

  it("uses the selection from the toolbar button, else the page", () => {
    assert.equal(planFromTab(tab, "  ")?.kind, "page");
    assert.equal(planFromTab(tab, "markiert")?.kind, "selection");
    assert.equal(planFromTab({ url: "about:blank" }, ""), null);
  });
});

describe("saving", () => {
  const page = "https://example.org/artikel";

  it("saves a selection as quote plus page and links them with the write scope", async () => {
    const { calls, fetcher } = server();
    const saved = await execute({ kind: "selection", text: "Ein Satz", page, title: "Artikel" }, new Bag(settings, fetcher, noWait), [
      "capture",
      "write",
    ]);
    assert.deepEqual(saved, { ids: ["id-1", "id-2"], linked: true, duplicate: false });
    assert.deepEqual(calls[0]?.body, { content: "Ein Satz", user_note: "Zitat aus Artikel", source: "extension" });
    assert.deepEqual(calls[1]?.body, { url: page, user_note: null, source: "extension" });
    assert.equal(calls[2]?.method, "PUT");
    assert.equal(calls[2]?.url, "https://bag.example.org/api/v1/items/id-1/links/id-2");
  });

  it("does not try to link with a capture-only token", async () => {
    const { calls, fetcher } = server();
    const saved = await execute({ kind: "selection", text: "Satz", page, title: "" }, new Bag(settings, fetcher, noWait), ["capture"]);
    assert.equal(saved.linked, false);
    assert.equal(calls.length, 2);
    assert.equal(quoteNote("", page), `Zitat aus ${page}`);
  });

  it("sends a downloaded image as a file, else saves its address", async () => {
    const one = server();
    await execute({ kind: "image", src: "https://cdn.example.org/a/foto", page, title: "Galerie" }, new Bag(settings, one.fetcher, noWait), [
      "capture",
    ], async () => new Blob(["jpeg"], { type: "image/jpeg" }));
    assert.equal(one.calls[0]?.url.endsWith("/capture/file"), true);
    assert.equal(((one.calls[0]?.body as FormData).get("file") as File).name, "foto.jpg");

    const two = server();
    await execute({ kind: "image", src: "https://cdn.example.org/b.png", page, title: "" }, new Bag(settings, two.fetcher, noWait), ["capture"]);
    assert.deepEqual(two.calls[0]?.body, { url: "https://cdn.example.org/b.png", user_note: null, source: "extension" });
  });
});

describe("helpers", () => {
  it("normalizes the server address and asks only for its origin", () => {
    assert.equal(normalizeUrl(" https://bag.example.org/ "), "https://bag.example.org");
    assert.throws(() => normalizeUrl("ftp://x"));
    assert.throws(() => normalizeUrl("https://x/?a=1"));
    assert.equal(originPattern("https://bag.example.org:8443/sub"), "https://bag.example.org:8443/*");
  });

  it("names images safely", () => {
    assert.equal(imageName("https://x/a/b%2F..%2Fevil", "image/png"), "b_.._evil.png");
    assert.equal(imageName("https://x/", "image/webp"), "bild.webp");
    assert.equal(imageName("https://x/pic.jpeg", "image/jpeg"), "pic.jpeg");
  });
});

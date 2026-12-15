import { chromium, expect, request, test } from "@playwright/test";
import { cpSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { uniqueWord } from "./support";

// The browser extension (apps/extension, vision C-01) loaded into Chromium, saving into the
// e2e stack. scripts/e2e.sh mounts the built extension at E2E_EXTENSION.
const source = process.env.E2E_EXTENSION;

test("the extension saves a quote and its page, linked, with a scoped token", async ({ baseURL }, info) => {
  test.skip(!source || info.project.name !== "chromium", "needs the built extension and Chromium");
  const word = uniqueWord(info, "erweiterung");
  const base = new URL(baseURL!).origin;

  // A token that may save and link, created like a person would on the token page.
  const api = await request.newContext({ baseURL: base, extraHTTPHeaders: { "X-Bag-Csrf": "1" } });
  const login = await api.post("/api/v1/session", {
    data: { username: process.env.E2E_USER ?? "e2e", password: process.env.E2E_PASSWORD ?? "" },
  });
  expect(login.ok()).toBe(true);
  const created = await api.post("/api/v1/tokens", { data: { name: `extension ${word}`, scopes: ["capture", "write"] } });
  expect(created.status()).toBe(201);
  const { token } = (await created.json()) as { token: string };

  // Automation cannot click the permission prompt, so this copy is granted the Bag origin in
  // its manifest; the shipped extension asks for it on the options page.
  const dir = mkdtempSync(join(tmpdir(), "bag-extension-"));
  cpSync(source!, dir, { recursive: true });
  const manifest = JSON.parse(readFileSync(join(dir, "manifest.json"), "utf-8")) as Record<string, unknown>;
  writeFileSync(join(dir, "manifest.json"), JSON.stringify({ ...manifest, host_permissions: [`${base}/*`] }));

  const context = await chromium.launchPersistentContext(mkdtempSync(join(tmpdir(), "bag-profile-")), {
    channel: "chromium",
    args: [`--disable-extensions-except=${dir}`, `--load-extension=${dir}`],
  });
  try {
    const worker = context.serviceWorkers()[0] ?? (await context.waitForEvent("serviceworker"));
    const id = new URL(worker.url()).host;

    const options = await context.newPage();
    await options.goto(`chrome-extension://${id}/options.html`);
    await options.getByLabel("Adresse deiner Tasche").fill(base);
    await options.getByLabel("Token").fill(token);
    await options.getByRole("button", { name: "Prüfen und speichern" }).click();
    await expect(options.getByRole("status")).toContainText("der Token darf einstecken, ändern");

    const page = `https://example.org/${word}`;
    const saved = (await worker.evaluate(
      ([text, url]) =>
        (globalThis as unknown as { bagSave: (plan: unknown) => Promise<unknown> }).bagSave({
          kind: "selection",
          text,
          page: url,
          title: "Testseite",
        }),
      [`Ein Zitat ${word}`, page],
    )) as { ids: string[]; linked: boolean };
    expect(saved.linked).toBe(true);
    const [quote, pageItem] = saved.ids;

    const item = (await (await api.get(`/api/v1/items/${quote}`)).json()) as Record<string, unknown>;
    expect(item).toMatchObject({ content: `Ein Zitat ${word}`, user_note: "Zitat aus Testseite", source: "extension" });
    const links = JSON.stringify(await (await api.get(`/api/v1/items/${quote}/links`)).json());
    expect(links).toContain(pageItem);
  } finally {
    await context.close();
    await api.dispose();
  }
});

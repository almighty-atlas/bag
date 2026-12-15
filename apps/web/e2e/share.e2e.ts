import { expect, test, type Page } from "@playwright/test";

import { PNG, idsFound, signIn, uniqueWord } from "./support";

/*
 * The Web Share Target end to end: the real sw.js takes the multipart POST to /share,
 * stores it in the bag-share cache and redirects to #/share?batch=…; the app saves it.
 * A share sheet cannot be driven by Playwright, so the page submits the same multipart
 * form the operating system would send (manifest.webmanifest, share_target).
 */

interface Share {
  url?: string;
  title?: string;
  text?: string;
  file?: { name: string; mimeType: string; buffer: Buffer };
}

/** Waits until the production service worker controls the page. */
async function controlled(page: Page): Promise<void> {
  await page.evaluate(() => navigator.serviceWorker.ready);
  await expect.poll(() => page.evaluate(() => navigator.serviceWorker.controller !== null)).toBe(true);
}

/** Posts a share like the share sheet does and waits for the capture form it opens. */
async function share(page: Page, fields: Share): Promise<string> {
  await page.evaluate(
    (values) => {
      const form = document.createElement("form");
      form.method = "post";
      form.action = "/share";
      form.enctype = "multipart/form-data";
      form.id = "e2e-share";
      for (const [name, value] of Object.entries(values)) {
        const input = document.createElement("input");
        input.type = "hidden";
        input.name = name;
        input.value = value;
        form.append(input);
      }
      const files = document.createElement("input");
      files.type = "file";
      files.name = "files";
      form.append(files);
      document.body.append(form);
    },
    Object.fromEntries(
      Object.entries(fields).filter(([name, value]) => name !== "file" && value !== undefined),
    ) as Record<string, string>,
  );
  if (fields.file) await page.locator("#e2e-share input[type=file]").setInputFiles(fields.file);
  await page.evaluate(() => (document.getElementById("e2e-share") as HTMLFormElement).submit());
  await page.waitForURL(/#\/share\?batch=[0-9a-f-]{36}$/);
  await expect(page.getByText("Geteilter Inhalt, noch nicht gespeichert")).toBeVisible();
  return new URL(page.url()).hash.split("batch=")[1]!;
}

/** Waits until the API search for `word` returns exactly `count` items. */
async function foundTimes(page: Page, word: string, count: number): Promise<void> {
  await expect
    .poll(async () => (await idsFound(page, word)).length, { timeout: 15_000, message: `items with "${word}"` })
    .toBe(count);
}

test.beforeEach(async ({ page, browserName }) => {
  await signIn(page);
  test.skip(!(await page.evaluate(() => "serviceWorker" in navigator)), `no service workers in ${browserName}`);
  await controlled(page);
});

test("a shared link with its title is stored by the service worker and saved once", async ({ page }, info) => {
  const word = uniqueWord(info, "geteilterlink");
  await share(page, { url: `https://example.invalid/${word}`, title: `Titel ${word}` });
  // The link becomes the capture; the title moves into the note instead of being dropped.
  await expect(page.getByLabel("Text, Link oder Gedanken")).toHaveValue(`https://example.invalid/${word}`);
  await expect(page.getByLabel("Ein Gedanke dazu (optional)")).toHaveValue(`Titel ${word}`);
  await page.getByRole("button", { name: "In die Tasche" }).click();
  await expect(page.locator(".capture .notice.success")).toContainText("Gespeichert");
  await expect(page).toHaveURL(/#\/$/);
  await foundTimes(page, word, 1);

  // The batch is gone from the device: a reload lists nothing pending.
  await page.reload();
  await expect(page.getByRole("button", { name: "In die Tasche" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Offene geteilte Inhalte" })).toHaveCount(0);
});

test("a shared file waits on the device across a reload until it is saved", async ({ page }, info) => {
  const word = uniqueWord(info, "geteiltedatei");
  const name = `${word} bild.png`;
  await share(page, { text: `Notiz ${word}`, file: { name, mimeType: "image/png", buffer: PNG } });
  await expect(page.getByText("1 Datei(en) warten")).toBeVisible();

  // Leaving without saving keeps the share in the cache; the feed offers it again.
  await page.goto("/#/");
  await page.reload();
  const pending = page.getByRole("region", { name: "Offene geteilte Inhalte" });
  await expect(pending.getByRole("heading", { name: "Noch nicht gespeichert (1)" })).toBeVisible();
  await expect(pending).toContainText(`Notiz ${word}`);
  await expect(pending).toContainText("1 Datei(en)");
  await pending.getByRole("link", { name: "Öffnen und speichern" }).click();

  await expect(page.getByLabel("Text, Link oder Gedanken")).toHaveValue(`Notiz ${word}`);
  await page.getByRole("button", { name: "In die Tasche" }).click();
  await expect(page.locator(".capture .notice.success")).toContainText("Gespeichert");
  // The text and the file are two items; saving the same batch again cannot add a third.
  await foundTimes(page, word, 2);
  await page.reload();
  await expect(page.getByRole("region", { name: "Offene geteilte Inhalte" })).toHaveCount(0);
});

test("a pending share is discarded only after the confirmation", async ({ page }, info) => {
  const word = uniqueWord(info, "verworfen");
  await share(page, { text: `Wegwerfen ${word}` });
  await page.goto("/#/");
  const pending = page.getByRole("region", { name: "Offene geteilte Inhalte" });
  await expect(pending).toContainText(`Wegwerfen ${word}`);

  // Declining the dialog keeps it; accepting removes it without saving anything.
  page.once("dialog", (dialog) => void dialog.dismiss());
  await pending.getByRole("button", { name: "Verwerfen" }).click();
  await expect(pending).toContainText(`Wegwerfen ${word}`);
  page.once("dialog", (dialog) => void dialog.accept());
  await pending.getByRole("button", { name: "Verwerfen" }).click();
  await expect(pending).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("button", { name: "In die Tasche" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Offene geteilte Inhalte" })).toHaveCount(0);
  expect(await idsFound(page, word)).toEqual([]);
});

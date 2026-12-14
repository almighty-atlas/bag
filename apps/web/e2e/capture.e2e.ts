import { expect, test } from "@playwright/test";

import { PNG, saveText, search, signIn, uniqueWord, waitUntilFound } from "./support";

test.beforeEach(async ({ page }) => signIn(page));

test("a saved text shows its excerpt and is found by its words", async ({ page }, info) => {
  const word = uniqueWord(info, "notiz");
  await saveText(page, `Einkaufsliste ${word}\nzweite Zeile mit Details`);
  const row = page.locator("li.item-row", { hasText: word });
  await expect(row).toContainText("zweite Zeile");
  await waitUntilFound(page, word, word);
  await search(page, word);
  // Only search results carry the "found in" line.
  await expect(page.locator("li.item-row", { hasText: word }).locator(".reasons")).toContainText("Gefunden in");
});

test("l12: a saved text with an accent is found without it", async ({ page }, info) => {
  const word = uniqueWord(info, "markt");
  await saveText(page, `Café am Wochenmarkt ${word}`);
  await waitUntilFound(page, `cafe ${word}`, word);
  await search(page, `cafe ${word}`);
  await expect(page.locator("li.item-row", { hasText: word }).locator(".reasons")).toContainText("Gefunden in: Inhalt");
});

test("l7: pasting an image into the field saves it and keeps the typed text", async ({ page, context, browserName }, info) => {
  const typed = `Noch nicht gespeichert ${uniqueWord(info, "feld")}`;
  const field = page.getByLabel("Text, Link oder Gedanken");
  await field.fill(typed);
  if (browserName === "chromium") {
    // A real clipboard and a real Ctrl+V.
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.evaluate(async (bytes) => {
      const blob = new Blob([new Uint8Array(bytes)], { type: "image/png" });
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
    }, [...PNG]);
    await field.focus();
    await page.keyboard.press("ControlOrMeta+V");
  } else {
    // Headless Firefox and WebKit have no shared clipboard: hand the field a paste event.
    await field.evaluate((element, bytes) => {
      const file = new File([new Uint8Array(bytes)], "image.png", { type: "image/png" });
      const event = new Event("paste", { bubbles: true, cancelable: true });
      Object.defineProperty(event, "clipboardData", {
        value: { files: [file], getData: () => "" },
      });
      element.dispatchEvent(event);
    }, [...PNG]);
  }
  await expect(page.locator(".capture .notice.success")).toContainText("Gespeichert");
  await expect(page.locator("li.item-row", { hasText: "Zwischenablage" }).first()).toBeVisible();
  await expect(field).toHaveValue(typed);
});

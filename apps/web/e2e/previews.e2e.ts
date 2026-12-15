import { expect, test } from "@playwright/test";

import { gradientPng, saveText, signIn, uniqueWord } from "./support";

test("an uploaded image gets its preview in the feed without a reload, and in the detail view", async ({
  page,
}, info) => {
  await signIn(page);
  const name = `${uniqueWord(info, "bild")}.png`;
  await page.locator(".capture input[type=file]").setInputFiles({
    name,
    mimeType: "image/png",
    buffer: gradientPng(320, 240),
  });
  await expect(page.locator(".capture .notice.success")).toContainText("Gespeichert");
  const row = page.locator("li.item-row", { hasText: name });
  // The worker makes the thumbnail after the save; the feed refreshes itself until it is there.
  const card = row.locator(".thumb.card");
  await expect(card).toHaveAttribute("data-preview", "loaded", {
    timeout: 20_000,
  });
  const size = await card.locator("img").evaluate((image: HTMLImageElement) => image.naturalWidth);
  expect(size).toBeGreaterThan(1);

  await row.locator("a.item").click();
  await expect(page.locator(".thumb.detail")).toHaveAttribute("data-preview", "loaded");
});

test("an item pinned on one device is on the other device's Merkliste after a reload", async ({
  browser,
  page,
}, info) => {
  const word = uniqueWord(info, "zweitgeraet");
  await signIn(page);
  const second = await browser.newContext();
  const other = await second.newPage();
  try {
    await signIn(other);
    await other.goto("/#/merkliste");
    await expect(other.getByRole("heading", { name: "Merkliste" })).toBeVisible();

    await saveText(page, `Auf dem anderen Gerät ${word}`);
    const row = page.locator("li.item-row", { hasText: word });
    await row.locator("summary").click();
    await row.getByRole("button", { name: /Merken/ }).click();
    await expect(row.getByRole("button", { name: /Gemerkt/ })).toHaveAttribute("aria-pressed", "true");

    await other.reload();
    await expect(other.locator("li.item-row", { hasText: word })).toBeVisible();
  } finally {
    await second.close();
  }
});

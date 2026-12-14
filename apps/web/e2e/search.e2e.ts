import { expect, test } from "@playwright/test";

import { PNG, search, signIn } from "./support";

test.beforeEach(async ({ page }) => signIn(page));

test("a part of a filename finds the file as a partial hit", async ({ page }) => {
  const digits = String(1_000_000 + Math.floor(Math.random() * 8_999_999));
  const name = `IMG_${digits}.png`;
  await page.locator(".capture input[type=file]").setInputFiles({ name, mimeType: "image/png", buffer: PNG });
  await expect(page.locator(".capture .notice.success")).toContainText("Gespeichert");
  await search(page, digits.slice(2, 6));
  const row = page.locator("li.item-row", { hasText: name });
  await expect(row).toBeVisible();
  await expect(row.locator(".reasons")).toContainText("Teiltreffer in");
});

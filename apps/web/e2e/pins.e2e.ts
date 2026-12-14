import { expect, test } from "@playwright/test";

import { saveText, signIn, uniqueWord } from "./support";

test.beforeEach(async ({ page }) => signIn(page));

test("Merken puts an item on the Merkliste; removing it can be undone", async ({ page }, info) => {
  const word = uniqueWord(info, "pin");
  await saveText(page, `Merktest ${word}`);
  const row = page.locator("li.item-row", { hasText: word });
  await row.locator("summary").click();
  await row.getByRole("button", { name: /Merken/ }).click();
  await expect(row.getByRole("button", { name: /Gemerkt/ })).toHaveAttribute("aria-pressed", "true");

  await page.goto("/#/merkliste");
  await expect(page.getByRole("heading", { name: "Merkliste" })).toBeVisible();
  const pinned = page.locator("li.item-row", { hasText: word });
  await expect(pinned).toBeVisible();
  await pinned.locator("summary").click();
  await pinned.getByRole("button", { name: /Gemerkt/ }).click();
  await expect(pinned).toHaveCount(0);
  await page.getByRole("button", { name: "Rückgängig" }).click();
  await expect(page.locator("li.item-row", { hasText: word })).toBeVisible();
});

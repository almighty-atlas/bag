import { expect, test, type Page } from "@playwright/test";

import { saveText, signIn, uniqueWord, waitUntilFound } from "./support";

test.beforeEach(async ({ page }) => signIn(page));

async function openItem(page: Page, word: string): Promise<void> {
  await page.goto("/#/");
  await page.locator("li.item-row", { hasText: word }).locator("a.item").click();
  await expect(page.getByRole("heading", { name: "Verknüpft" })).toBeVisible();
}

test("two items are linked from a search, shown on both sides, unlinked and linked again", async ({ page }, info) => {
  const first = uniqueWord(info, "erstes");
  const second = uniqueWord(info, "zweites");
  await saveText(page, `Rezept ${first}`);
  await saveText(page, `Zutaten ${second}`);
  await waitUntilFound(page, second, second);

  await openItem(page, first);
  await page.getByRole("button", { name: "Verknüpfen…" }).click();
  const box = page.getByRole("searchbox", { name: "Einträge suchen" });
  await expect(box).toBeFocused();
  await box.fill(second);
  await box.press("Enter");
  await page.locator(".picker-results label", { hasText: second }).click();
  await page.getByRole("button", { name: "1 verknüpfen" }).click();
  await expect(page.locator(".link-picker .notice.success")).toContainText("1 verknüpft");
  const links = page.locator(".link-list");
  await expect(links).toContainText(second);

  // The other side shows the same link.
  await links.getByRole("link", { name: new RegExp(second) }).click();
  await expect(page.locator(".link-list")).toContainText(first);

  await page.getByRole("button", { name: `Verknüpfung mit „Rezept ${first}“ lösen` }).click();
  await expect(page.locator(".link-list")).toHaveCount(0);
  await expect(page.locator(".links .notice.success")).toContainText("Beide Einträge bleiben erhalten");
  await page.getByRole("button", { name: "Rückgängig" }).click();
  await expect(page.locator(".link-list")).toContainText(first);
});

test("the link panel works with the keyboard alone", async ({ page, browserName }, info) => {
  test.skip(browserName === "webkit", "keyboard path; the iPhone project uses touch");
  const first = uniqueWord(info, "tastatur");
  const second = uniqueWord(info, "ziel");
  await saveText(page, `Ausgang ${first}`);
  await saveText(page, `Ziel ${second}`);
  await waitUntilFound(page, second, second);
  await openItem(page, first);

  await page.getByRole("button", { name: "Verknüpfen…" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("searchbox", { name: "Einträge suchen" })).toBeFocused();
  await page.keyboard.type(second);
  await page.keyboard.press("Enter");
  const option = page.locator(".picker-results label", { hasText: second }).locator("input");
  await option.focus();
  await page.keyboard.press("Space");
  await expect(option).toBeChecked();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "1 verknüpfen" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator(".link-list")).toContainText(second);
  // After linking, the keyboard is back in the search box, ready for the next search.
  await expect(page.getByRole("searchbox", { name: "Einträge suchen" })).toBeFocused();

  await page.keyboard.press("Escape");
  await expect(page.locator(".link-picker")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Verknüpfen…" })).toBeFocused();
});

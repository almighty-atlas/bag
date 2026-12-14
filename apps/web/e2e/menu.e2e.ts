import { expect, test } from "@playwright/test";

import { saveText, signIn, uniqueWord } from "./support";

test.beforeEach(async ({ page }) => signIn(page));

test("l10: the ⋯ menu opens by keyboard and closes with Escape", async ({ page }, info) => {
  test.skip(info.project.name === "iphone", "keyboard path; the phone uses touch");
  const word = uniqueWord(info, "menu");
  await saveText(page, `Menütest ${word}`);
  const row = page.locator("li.item-row", { hasText: word });
  const details = row.locator("details.row-actions");
  const summary = details.locator("summary");

  await summary.focus();
  await page.keyboard.press("Enter");
  await expect(details.locator(".actions-menu")).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(details.locator(".actions-menu :focus")).toHaveCount(1);
  await page.keyboard.press("Escape");
  await expect(details).not.toHaveAttribute("open", "");
  await expect(details.locator(".actions-menu")).toHaveCount(0);
  await expect(summary).toBeFocused();

  // Escape with the focus still on ⋯, also pressed right after Enter (before the menu has
  // rendered), and a click next to the open menu.
  await page.keyboard.press("Enter");
  await expect(details.locator(".actions-menu")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(details).not.toHaveAttribute("open", "");
  await page.keyboard.press("Enter");
  await page.keyboard.press("Escape");
  await expect(details).not.toHaveAttribute("open", "");
  await expect(details.locator(".actions-menu")).toHaveCount(0);
  await page.keyboard.press("Enter");
  await expect(details.locator(".actions-menu")).toBeVisible();
  await page.locator(".capture").click({ position: { x: 5, y: 5 } });
  await expect(details).not.toHaveAttribute("open", "");
});

test("the ⋯ menu opens and closes by touch", async ({ page }, info) => {
  test.skip(info.project.name !== "iphone", "touch path");
  const word = uniqueWord(info, "touch");
  await saveText(page, `Touchtest ${word}`);
  const details = page.locator("li.item-row", { hasText: word }).locator("details.row-actions");
  await details.locator("summary").tap();
  await expect(details.getByRole("button", { name: /Merken/ })).toBeVisible();
  await page.locator(".capture").tap({ position: { x: 5, y: 5 } });
  await expect(details).not.toHaveAttribute("open", "");
});

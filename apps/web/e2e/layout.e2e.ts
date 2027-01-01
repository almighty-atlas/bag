import { expect, test } from "@playwright/test";

import { overflowsSideways, signIn } from "./support";

test.beforeEach(async ({ page }) => signIn(page));

test("the feed never scrolls sideways from 320 to 1280 px", async ({ page }, info) => {
  test.skip(info.project.name === "iphone", "the phone keeps its own viewport");
  for (const width of [320, 390, 768, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => overflowsSideways(page), { message: `${width} px` }).toBe(false);
  }
});

test("on a phone the bar shows the main pages and 'Mehr' opens the rest, without sideways scrolling", async ({ page }, info) => {
  test.skip(info.project.name !== "iphone", "phone layout");
  expect(await overflowsSideways(page)).toBe(false);
  const toggle = page.getByRole("button", { name: "Mehr", exact: true });
  await expect(toggle).toBeVisible();
  await expect(page.getByRole("link", { name: "Merkliste" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Papierkorb" })).toBeHidden();
  await toggle.tap();
  await expect(page.getByRole("link", { name: "Papierkorb" })).toBeVisible();
  await page.getByRole("link", { name: "Merkliste" }).tap();
  await expect(page.getByRole("heading", { name: "Merkliste" })).toBeVisible();
  expect(await overflowsSideways(page)).toBe(false);
});

import { expect, test } from "@playwright/test";

import { overflowsSideways, signIn } from "./support";

test.beforeEach(async ({ page }) => signIn(page));

test("the timeline shows a year of days and a day opens as a search", async ({ page }) => {
  // A day far in the past that no other test uses.
  const word = `zeitwort${Math.floor(Math.random() * 1e9)}`;
  const response = await page.request.post("/api/v1/capture/text", {
    data: { content: `${word} vom Jahrmarkt`, captured_at: "2003-07-09T12:00:00Z" },
    headers: { "X-Bag-Csrf": "1" },
  });
  expect(response.status()).toBe(201);

  await page.goto("/#/zeitstrahl?jahr=2003");
  await expect(page.getByRole("heading", { name: "Zeitstrahl" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Heute vor einem Jahr" })).toBeVisible();
  const day = page.getByRole("link", { name: /^9\. Juli 2003: \d+ (Eintrag|Einträge)$/ });
  await expect(day).toBeVisible();
  expect(await overflowsSideways(page)).toBe(false);
  await day.click();
  await expect(page.getByRole("searchbox", { name: "Suchen" })).toHaveValue("am:2003-07-09");
  await expect(page.getByRole("list", { name: "Erkannte Filter" })).toContainText("Zeitraum: 2003-07-09");
  await expect(page.locator("li.item-row", { hasText: word })).toBeVisible();

  // The year navigation moves between years.
  await page.goto("/#/zeitstrahl?jahr=2003");
  await page.getByRole("link", { name: "Jahr 2004" }).click();
  await expect(page.getByRole("region", { name: "Jahr 2004" })).toBeVisible();
});

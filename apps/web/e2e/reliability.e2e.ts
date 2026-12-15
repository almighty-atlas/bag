import { expect, test } from "@playwright/test";

import { idsFound, saveText, signIn, uniqueWord, waitUntilFound } from "./support";

test.beforeEach(async ({ page }) => signIn(page));

// Page routes do not see requests a service worker forwards (WebKit), so this test runs without it.
test.describe(() => {
  test.use({ serviceWorkers: "block" });

  test("a save whose answer is lost warns, and saving again unchanged creates no duplicate", async ({ page }, info) => {
    const word = uniqueWord(info, "verlust");
    const content = `Antwort verloren ${word}`;
    // The server stores the capture, but the answer never reaches the page.
    await page.route("**/api/v1/capture/text", async (route) => {
      await route.fetch();
      await route.abort("connectionreset");
    });
    const field = page.getByLabel("Text, Link oder Gedanken");
    await field.fill(content);
    await page.getByRole("button", { name: "In die Tasche" }).click();
    const notice = page.locator(".capture .notice.warning");
    await expect(notice).toContainText("Speichern nicht bestätigt");
    await expect(notice).toContainText("kein Duplikat");
    await expect(field).toHaveValue(content);

    await page.unroute("**/api/v1/capture/text");
    await page.getByRole("button", { name: "In die Tasche" }).click();
    await expect(page.locator(".capture .notice.success")).toContainText("Gespeichert");
    await waitUntilFound(page, word, word);
    expect(await idsFound(page, word)).toHaveLength(1);
    await expect(page.locator("li.item-row", { hasText: word })).toHaveCount(1);
  });
});

test("an expired sign-in refuses the save visibly and keeps the text", async ({ page }, info) => {
  const word = uniqueWord(info, "abgelaufen");
  const content = `Nach dem Abmelden ${word}`;
  // Another tab signs out: the session ends on the server while this page still shows the feed.
  const ended = await page.request.delete("/api/v1/session", {
    headers: { "X-Bag-Csrf": "1" },
  });
  expect(ended.ok()).toBe(true);

  const field = page.getByLabel("Text, Link oder Gedanken");
  await field.fill(content);
  await page.getByRole("button", { name: "In die Tasche" }).click();
  await expect(page.locator(".capture .notice.error")).toContainText("Nicht gespeichert");
  await expect(page.locator(".capture .notice.success")).toHaveCount(0);
  await expect(field).toHaveValue(content);

  await signIn(page);
  expect(await idsFound(page, word)).toHaveLength(0);
});

test("a long excerpt is clamped to two lines in the feed", async ({ page }, info) => {
  await page.setViewportSize({ width: 360, height: 740 });
  const word = uniqueWord(info, "lang");
  const long = Array.from({ length: 40 }, (_, i) => `Satzteil${i}`).join(" ");
  await saveText(page, `${word}\n${long}`);
  // Without a title the excerpt is the headline; either way it carries the clamp.
  const clamp = page.locator("li.item-row", { hasText: word }).locator(".clamp");
  await expect(clamp).toBeVisible();
  const box = await clamp.evaluate((element) => {
    const lineHeight = parseFloat(getComputedStyle(element).lineHeight);
    return {
      height: element.clientHeight,
      full: element.scrollHeight,
      lineHeight,
    };
  });
  expect(box.full).toBeGreaterThan(box.height);
  expect(box.height).toBeLessThanOrEqual(Math.ceil(box.lineHeight * 2) + 1);
});

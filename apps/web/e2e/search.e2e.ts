import { expect, test } from "@playwright/test";

import { PNG, pdf, search, signIn, waitUntilFound } from "./support";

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

test("the query language filters, facets narrow and a search can be saved", async ({ page }) => {
  const word = `sprache${Math.floor(Math.random() * 1e9)}`;
  for (const [content, note] of [
    [`${word} Notiz eins`, null],
    [`${word} Notiz zwei`, "mit Anmerkung"],
  ] as const) {
    const response = await page.request.post("/api/v1/capture/text", {
      data: { content, user_note: note },
      headers: { "X-Bag-Csrf": "1" },
    });
    expect(response.status()).toBe(201);
  }
  await waitUntilFound(page, word, "Notiz zwei");

  // A typed filter becomes a chip and narrows the hits.
  await search(page, `${word} hat:notiz`);
  await expect(page.getByRole("list", { name: "Erkannte Filter" })).toContainText("hat Notiz");
  await expect(page.locator("li.item-row")).toHaveCount(1);
  await expect(page.locator("li.item-row")).toContainText("Notiz zwei");
  await page.getByRole("button", { name: "Filter „hat Notiz“ entfernen" }).click();
  await expect(page.getByRole("searchbox", { name: "Suchen" })).toHaveValue(word);
  await expect(page.locator("li.item-row")).toHaveCount(2);

  // Save the search, find it as a link, open it and forget it again.
  const name = `Gespeichert ${word}`;
  await search(page, `${word} -hat:notiz`);
  await expect(page.locator("li.item-row")).toHaveCount(1);
  await page.getByRole("button", { name: "Suche speichern" }).click();
  await page.getByLabel("Name der Suche").fill(name);
  await page.getByRole("button", { name: "Speichern", exact: true }).click();
  const saved = page.getByRole("navigation", { name: "Gespeicherte Suchen" }).getByRole("link", { name });
  await expect(saved).toBeVisible();
  await page.goto("/#/");
  await saved.click();
  await expect(page.getByRole("searchbox", { name: "Suchen" })).toHaveValue(`${word} -hat:notiz`);
  await expect(page.locator("li.item-row")).toHaveCount(1);
  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: `Gespeicherte Suche „${name}“ entfernen` }).click();
  await expect(saved).toHaveCount(0);
});

test("a PDF hit names its page and opens that page's text", async ({ page }) => {
  const word = `seitenwort${Math.floor(Math.random() * 1e9)}`;
  const name = `vertrag-${word}.pdf`;
  await page.locator(".capture input[type=file]").setInputFiles({
    name,
    mimeType: "application/pdf",
    buffer: pdf(["Deckblatt", "Inhalt ohne Treffer", `Die Frist ${word} gilt`]),
  });
  await expect(page.locator(".capture .notice.success")).toContainText("Gespeichert");
  await waitUntilFound(page, `frist ${word}`, '"page":3');
  await search(page, `frist ${word}`);
  const row = page.locator("li.item-row", { hasText: name });
  await expect(row.locator(".reasons")).toContainText("Seite 3");
  await row.locator("a.item").click();
  const view = page.getByRole("region", { name: "Seite 3" });
  await expect(view.getByRole("heading")).toHaveText("Seite 3 von 3");
  await expect(view.locator("mark").first()).toHaveText("Frist");
  await view.getByRole("link", { name: "← Seite 2" }).click();
  await expect(page.getByRole("region", { name: "Seite 2" })).toContainText("Inhalt ohne Treffer");
});

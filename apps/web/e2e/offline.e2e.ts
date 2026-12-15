import { expect, test } from "@playwright/test";

import { PNG, idsFound, signIn, uniqueWord, waitUntilFound } from "./support";

test.beforeEach(async ({ page }) => signIn(page));

// ADR-0035: without a connection the form keeps captures in the outbox; they are sent once
// the app opens again with a connection, exactly once each.
test("text and a file saved offline wait in the outbox and are sent after reopening", async ({ page, context }, info) => {
  const word = uniqueWord(info, "funkloch");
  const outbox = page.getByRole("region", { name: "Ausgangskorb" });

  await context.setOffline(true);
  const field = page.getByLabel("Text, Link oder Gedanken");
  await field.fill(`Offline gedacht ${word}`);
  await page.getByRole("button", { name: "In die Tasche" }).click();
  await expect(page.locator(".capture .notice.warning")).toContainText("wartet im Ausgangskorb");
  await expect(field).toHaveValue("");
  await expect(outbox).toContainText("1 wartet auf Verbindung");

  await page.locator(".capture input[type=file]").setInputFiles({ name: `${word}.png`, mimeType: "image/png", buffer: PNG });
  await expect(outbox).toContainText("2 warten auf Verbindung");
  await expect(outbox).toContainText(`${word}.png`);

  // Reopen with a connection: the form's own state is gone, only the outbox can deliver.
  await context.setOffline(false);
  await page.reload();
  await expect(outbox).toHaveCount(0);
  await waitUntilFound(page, word, word);
  await expect.poll(async () => (await idsFound(page, word)).length, { timeout: 15_000 }).toBe(2);
  await expect(page.locator("li.item-row", { hasText: word })).toHaveCount(2);
});

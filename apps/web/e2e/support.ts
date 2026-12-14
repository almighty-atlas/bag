import { expect, type Page, type TestInfo } from "@playwright/test";

/** A word no other test or run uses, so searches and rows stay unambiguous in a shared Bag. */
export function uniqueWord(info: TestInfo, stem: string): string {
  const letters = "abcdefghijklmnopqrstuvwxyz";
  const random = Array.from({ length: 8 }, () => letters[Math.floor(Math.random() * 26)]).join("");
  return `${stem}${info.project.name.replace(/[^a-z]/g, "")}${random}`;
}

/** Signs in through the API; the session cookie is shared with the page. */
export async function signIn(page: Page): Promise<void> {
  const response = await page.request.post("/api/v1/session", {
    data: { username: process.env.E2E_USER ?? "e2e", password: process.env.E2E_PASSWORD ?? "" },
    headers: { "X-Bag-Csrf": "1" },
  });
  expect(response.status(), await response.text()).toBe(200);
  await page.goto("/#/");
  await expect(page.getByRole("button", { name: "In die Tasche" })).toBeVisible();
}

/** Saves a text through the capture form and waits for its row. */
export async function saveText(page: Page, content: string): Promise<void> {
  await page.getByLabel("Text, Link oder Gedanken").fill(content);
  await page.getByRole("button", { name: "In die Tasche" }).click();
  await expect(page.locator(".capture .notice.success")).toContainText("Gespeichert");
  await expect(page.locator("li.item-row", { hasText: content.split("\n")[0]! })).toBeVisible();
}

/** Runs a search from the feed's search box. */
export async function search(page: Page, query: string): Promise<void> {
  const box = page.getByRole("searchbox", { name: "Suchen" });
  await box.fill(query);
  await box.press("Enter");
}

/** Waits until the API search for `query` returns a result containing `text` (indexing is async). */
export async function waitUntilFound(page: Page, query: string, text: string): Promise<void> {
  await expect
    .poll(
      async () => {
        const response = await page.request.get(`/api/v1/search?q=${encodeURIComponent(query)}`);
        return JSON.stringify(await response.json()).includes(text);
      },
      { timeout: 15_000, message: `search "${query}" finds "${text}"` },
    )
    .toBe(true);
}

/** A valid 1×1 PNG. */
export const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
  "base64",
);

/** The page scrolls sideways when its content is wider than the viewport. */
export async function overflowsSideways(page: Page): Promise<boolean> {
  return page.evaluate(() => {
    const root = document.scrollingElement ?? document.documentElement;
    return root.scrollWidth > root.clientWidth + 1;
  });
}

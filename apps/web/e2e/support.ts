import { expect, type Page, type TestInfo } from "@playwright/test";
import { deflateSync } from "node:zlib";

/** A word no other test or run uses, so searches and rows stay unambiguous in a shared Bag. */
export function uniqueWord(info: TestInfo, stem: string): string {
  const letters = "abcdefghijklmnopqrstuvwxyz";
  const random = Array.from({ length: 8 }, () => letters[Math.floor(Math.random() * 26)]).join("");
  return `${stem}${info.project.name.replace(/[^a-z]/g, "")}${random}`;
}

/** Signs in through the API; the session cookie is shared with the page. */
export async function signIn(page: Page): Promise<void> {
  const response = await page.request.post("/api/v1/session", {
    data: {
      username: process.env.E2E_USER ?? "e2e",
      password: process.env.E2E_PASSWORD ?? "",
    },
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
        // Only the results: the response also repeats the query (`text`, `filters`).
        const body = (await response.json()) as { results?: unknown };
        return JSON.stringify(body.results ?? []).includes(text);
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

const CRC_TABLE = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});

function crc32(bytes: Buffer): number {
  let c = 0xffffffff;
  for (const byte of bytes) c = CRC_TABLE[(c ^ byte) & 0xff]! ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type: string, data: Buffer): Buffer {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(body));
  return Buffer.concat([length, body, crc]);
}

/** A valid RGB PNG of the given size with a color gradient, big enough for a real thumbnail. */
export function gradientPng(width: number, height: number): Buffer {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header.set([8, 2, 0, 0, 0], 8); // 8 bit, RGB, deflate, no filter method, no interlace
  const rows = Buffer.alloc(height * (1 + width * 3));
  for (let y = 0; y < height; y++) {
    const row = y * (1 + width * 3);
    for (let x = 0; x < width; x++) rows.set([(x * 255) / width, (y * 255) / height, 128], row + 1 + x * 3);
  }
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", header),
    chunk("IDAT", deflateSync(rows)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

/** Item IDs whose search results contain `word` (the API search, not the page). */
export async function idsFound(page: Page, word: string): Promise<string[]> {
  const response = await page.request.get(`/api/v1/search?q=${encodeURIComponent(word)}`);
  const body = (await response.json()) as { results: { id: string }[] };
  return body.results.map((result) => result.id);
}

/** A minimal PDF with one Helvetica text line per page (ASCII only), with a correct xref table. */
export function pdf(pages: string[]): Buffer {
  const objects: string[] = [];
  const pageIds = pages.map((_, index) => 4 + index * 2);
  objects[1] = "<< /Type /Catalog /Pages 2 0 R >>";
  objects[2] = `<< /Type /Pages /Kids [${pageIds.map((id) => `${id} 0 R`).join(" ")}] /Count ${pages.length} >>`;
  objects[3] = "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>";
  pages.forEach((text, index) => {
    const stream = `BT /F1 12 Tf 10 50 Td (${text.replace(/[\\()]/g, "\\$&")}) Tj ET`;
    objects[4 + index * 2] =
      "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 100] " +
      `/Resources << /Font << /F1 3 0 R >> >> /Contents ${5 + index * 2} 0 R >>`;
    objects[5 + index * 2] = `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`;
  });
  let body = "%PDF-1.4\n";
  const offsets: number[] = [];
  for (let id = 1; id < objects.length; id += 1) {
    offsets[id] = body.length;
    body += `${id} 0 obj\n${objects[id]}\nendobj\n`;
  }
  const xref = body.length;
  body += `xref\n0 ${objects.length}\n0000000000 65535 f \n`;
  for (let id = 1; id < objects.length; id += 1) body += `${String(offsets[id]).padStart(10, "0")} 00000 n \n`;
  body += `trailer\n<< /Size ${objects.length} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(body, "latin1");
}

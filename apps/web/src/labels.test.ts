import { describe, expect, it } from "vitest";
import {
  importLabel,
  sourceLabel,
  linkCheckNotice,
  linkStatusLabel,
  processorLabel,
  recognisedLabel,
} from "./labels";

describe("recognisedLabel", () => {
  it("says nothing for text read directly", () => {
    expect(recognisedLabel(null)).toBeNull();
    expect(recognisedLabel(undefined)).toBeNull();
    expect(recognisedLabel({ pages: [], confidence: null })).toBeNull();
  });

  it("names OCR for an image with its confidence", () => {
    expect(recognisedLabel({ pages: null, confidence: 91.6 })).toBe(
      "Im Bild erkannt (OCR, Sicherheit 92 %) – kann Lesefehler enthalten.",
    );
    expect(recognisedLabel({ pages: null, confidence: null })).toBe(
      "Im Bild erkannt (OCR) – kann Lesefehler enthalten.",
    );
  });

  it("names the scanned PDF pages", () => {
    expect(recognisedLabel({ pages: [2], confidence: null })).toBe(
      "Seite 2 eingescannt und per OCR erkannt – kann Lesefehler enthalten.",
    );
    expect(recognisedLabel({ pages: [1, 3], confidence: null })).toBe(
      "Seiten 1, 3 eingescannt und per OCR erkannt – kann Lesefehler enthalten.",
    );
  });

  it("labels the OCR run in the processing table", () => {
    expect(processorLabel("ocr")).toBe("Text im Bild erkennen");
  });
});

describe("link watcher labels", () => {
  it("badges only pages that are gone or changed", () => {
    expect(linkStatusLabel("gone")).toBe("Seite offline");
    expect(linkStatusLabel("unreachable")).toBe("Seite offline");
    expect(linkStatusLabel("changed")).toBe("Seite verändert");
    for (const quiet of ["ok", "failing", "skipped", null, undefined])
      expect(linkStatusLabel(quiet)).toBeNull();
  });

  it("explains what happened and that the saved version is kept", () => {
    const base = {
      checked_at: "2026-11-02T10:00:00Z",
      since: "2026-10-01T10:00:00Z",
    };
    const day = new Date(base.since).toLocaleDateString();
    expect(linkCheckNotice({ ...base, status: "gone", http_status: 410 })).toBe(
      `Die Seite gibt es nicht mehr (HTTP 410, festgestellt am ${day}). Die Tasche hat die gespeicherte Fassung behalten.`,
    );
    expect(
      linkCheckNotice({ ...base, status: "unreachable", http_status: null }),
    ).toContain(`seit ${day} nicht erreichbar`);
    expect(
      linkCheckNotice({ ...base, status: "changed", http_status: 200 }),
    ).toContain("stark verändert");
    expect(
      linkCheckNotice({ ...base, status: "ok", http_status: 200 }),
    ).toBeNull();
    expect(
      linkCheckNotice({ ...base, status: "failing", http_status: 503 }),
    ).toBeNull();
    expect(linkCheckNotice(null)).toBeNull();
  });
});

describe("importLabel", () => {
  it("names the app an item was imported from", () => {
    expect(importLabel("import:pocket")).toBe("importiert aus Pocket");
    expect(importLabel("import:apple-notes")).toBe(
      "importiert aus Apple Notizen",
    );
    expect(importLabel("import:neu")).toBe("importiert aus neu");
    expect(importLabel("web")).toBeNull();
  });
});

describe("sourceLabel", () => {
  it("says how an item came in when that is not the usual way", () => {
    expect(sourceLabel("mail")).toBe("per E-Mail");
    expect(sourceLabel("import:keep")).toBe("importiert aus Google Keep");
    expect(sourceLabel("web")).toBeNull();
    expect(processorLabel("mail_text")).toBe("E-Mail lesen");
  });
});

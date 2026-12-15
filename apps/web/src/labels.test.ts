import { describe, expect, it } from "vitest";
import { processorLabel, recognisedLabel } from "./labels";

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

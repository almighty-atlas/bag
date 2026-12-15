/**
 * Words for the person, not for the server: item kinds, processing states and processor names.
 * Unknown values from a newer server are shown as sent instead of being hidden.
 */

const KIND: Record<string, string> = {
  text: "Text",
  url: "Link",
  image: "Bild",
  document: "Dokument",
  file: "Datei",
};

const ITEM_STATUS: Record<string, string> = {
  queued: "wartet auf Verarbeitung",
  processing: "wird verarbeitet",
  ready: "fertig",
  partial: "teilweise verarbeitet",
  failed: "Verarbeitung fehlgeschlagen",
};

const RUN_STATUS: Record<string, string> = {
  pending: "wartet",
  running: "läuft",
  succeeded: "erledigt",
  failed: "fehlgeschlagen",
  skipped: "übersprungen",
};

const PROCESSOR: Record<string, string> = {
  mime_detect: "Dateityp erkennen",
  text_extract: "Text auslesen",
  language: "Sprache erkennen",
  url_fetch: "Webseite abrufen",
  image_meta: "Bildgröße lesen",
  pdf_text: "PDF-Text auslesen",
  thumbnail: "Vorschaubild erstellen",
  ocr: "Text im Bild erkennen",
  mail_text: "E-Mail lesen",
};

/** Where OCR (ADR-0040) produced the extracted text; null when it was read directly. */
export function recognisedLabel(
  recognised:
    | { pages: number[] | null; confidence: number | null }
    | null
    | undefined,
): string | null {
  if (!recognised) return null;
  if (recognised.pages === null) {
    const sure =
      recognised.confidence === null
        ? ""
        : `, Sicherheit ${Math.round(recognised.confidence)} %`;
    return `Im Bild erkannt (OCR${sure}) – kann Lesefehler enthalten.`;
  }
  if (recognised.pages.length === 0) return null;
  const pages =
    recognised.pages.length === 1
      ? `Seite ${recognised.pages[0]}`
      : `Seiten ${recognised.pages.join(", ")}`;
  return `${pages} eingescannt und per OCR erkannt – kann Lesefehler enthalten.`;
}

const LANGUAGE: Record<string, string> = { de: "Deutsch", en: "Englisch" };

const label = (table: Record<string, string>, value: string): string =>
  Object.hasOwn(table, value) ? (table[value] as string) : value;

export const kindLabel = (kind: string): string => label(KIND, kind);
export const itemStatusLabel = (status: string): string =>
  label(ITEM_STATUS, status);
export const runStatusLabel = (status: string): string =>
  label(RUN_STATUS, status);
export const processorLabel = (processor: string): string =>
  label(PROCESSOR, processor);
export const languageLabel = (language: string): string =>
  label(LANGUAGE, language);

/** A short badge for the link watcher's verdict (ADR-0041); null when there is nothing to say. */
export function linkStatusLabel(
  status: string | null | undefined,
): string | null {
  switch (status) {
    case "gone":
    case "unreachable":
      return "Seite offline";
    case "changed":
      return "Seite verändert";
    default:
      return null;
  }
}

/** The detail notice for a saved page that is gone or changed; null while all is well. */
export function linkCheckNotice(
  check:
    | {
        status: string;
        since: string | null;
        checked_at: string;
        http_status: number | null;
      }
    | null
    | undefined,
): string | null {
  if (!check) return null;
  const since = new Date(check.since ?? check.checked_at).toLocaleDateString();
  switch (check.status) {
    case "gone":
      return `Die Seite gibt es nicht mehr (HTTP ${check.http_status ?? 404}, festgestellt am ${since}). Die Tasche hat die gespeicherte Fassung behalten.`;
    case "unreachable":
      return `Die Seite ist seit ${since} nicht erreichbar. Die Tasche hat die gespeicherte Fassung behalten.`;
    case "changed":
      return `Die Seite hat sich seit dem Speichern stark verändert (festgestellt am ${since}). Die gespeicherte Fassung zeigt, wie sie war.`;
    default:
      return null;
  }
}

const IMPORT_SOURCES: Record<string, string> = {
  bookmarks: "Browser-Lesezeichen",
  pocket: "Pocket",
  raindrop: "Raindrop",
  instapaper: "Instapaper",
  keep: "Google Keep",
  evernote: "Evernote",
  markdown: "Markdown-Ordner",
  obsidian: "Obsidian",
  "apple-notes": "Apple Notizen",
  telegram: "Telegram",
};

/** "per E-Mail" for mail items (ADR-0044), else the import source, else null. */
export function sourceLabel(source: string): string | null {
  if (source === "mail") return "per E-Mail";
  return importLabel(source);
}

/** "importiert aus Pocket" for items of a one-time import (ADR-0042); null otherwise. */
export function importLabel(source: string): string | null {
  if (!source.startsWith("import:")) return null;
  const name = source.slice("import:".length);
  return `importiert aus ${IMPORT_SOURCES[name] ?? name}`;
}

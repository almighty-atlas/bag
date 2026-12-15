import { useEffect, useRef, useState } from "preact/hooks";

import { ApiError, api, type PageText } from "./api";
import { href } from "./app";

/** The positive words of a query, without filter words, quotes and exclusions, for marking. */
export function markWords(query: string): string[] {
  return query
    .split(/\s+/)
    .filter((word) => word && !word.startsWith("-") && !/^[^\s:"]+:/.test(word) && word.toUpperCase() !== "OR")
    .map((word) => word.replace(/^["']+|["'.,;:!?]+$/g, ""))
    .filter((word) => word.length >= 2);
}

/** `text` split into plain and marked parts; every case-insensitive occurrence of a word is marked. */
export function markParts(text: string, words: string[]): { text: string; mark: boolean }[] {
  if (words.length === 0) return [{ text, mark: false }];
  const escaped = words.map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).sort((a, b) => b.length - a.length);
  // With one capturing group, split puts the matches at the odd positions.
  return text
    .split(new RegExp(`(${escaped.join("|")})`, "iu"))
    .map((part, index) => ({ text: part, mark: index % 2 === 1 }))
    .filter((part) => part.text !== "");
}

/** The text of one PDF page with the query's words marked, and paging to its neighbours. */
export function PageView({ id, page, query }: { id: string; page: number; query: string }) {
  const [found, setFound] = useState<PageText | null>(null);
  const [error, setError] = useState<string | null>(null);
  const section = useRef<HTMLElement>(null);
  useEffect(() => {
    let current = true;
    setFound(null);
    setError(null);
    api
      .page(id, page)
      .then((result) => {
        if (!current) return;
        setFound(result);
        section.current?.scrollIntoView?.({ block: "start" });
      })
      .catch((failure: unknown) => {
        if (!current) return;
        setError(
          failure instanceof ApiError && failure.status === 404
            ? `Seite ${page} hat keinen gespeicherten Text.`
            : "Die Seite konnte nicht geladen werden.",
        );
      });
    return () => {
      current = false;
    };
  }, [id, page]);
  const link = (target: number) => href({ name: "item", id, page: target, ...(query ? { query } : {}) });
  return (
    <section class="card page-view" ref={section} aria-label={`Seite ${page}`}>
      <h2>
        Seite {page}
        {found && <> von {found.pages}</>}
      </h2>
      {error && <p class="hint">{error}</p>}
      {found && (
        <>
          <pre class="original">
            {markParts(found.text, markWords(query)).map((part, index) =>
              part.mark ? <mark key={index}>{part.text}</mark> : part.text,
            )}
          </pre>
          {found.text === "" && <p class="hint">Diese Seite enthält keinen Text (zum Beispiel ein Bild oder Scan).</p>}
          <p class="row">
            {page > 1 && <a href={link(page - 1)}>← Seite {page - 1}</a>}
            {page < found.extracted_pages && <a href={link(page + 1)}>Seite {page + 1} →</a>}
            <a href={href({ name: "item", id })}>Ganzen Text zeigen</a>
          </p>
          {found.extracted_pages < found.pages && (
            <p class="hint">Text gespeichert für die ersten {found.extracted_pages} Seiten.</p>
          )}
        </>
      )}
    </section>
  );
}

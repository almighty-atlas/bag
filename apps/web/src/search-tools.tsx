import { useEffect, useState } from "preact/hooks";

import {
  ApiError,
  api,
  type Facet,
  type QueryFilter,
  type SavedSearch,
  type SearchFacets,
} from "./api";
import { FEED, href } from "./app";
import { Notice, type NoticeState } from "./notice";

/** The browser's time zone, so `jahr:2026` means the year as the user lives it. */
export function timeZone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
}

const KIND_WORDS: Record<string, string> = {
  text: "Text",
  url: "Link",
  image: "Bild",
  document: "Dokument",
  file: "Datei",
  "application/pdf": "PDF",
  "message/rfc822": "E-Mail",
  link: "Link",
  bild: "Bild",
  dokument: "Dokument",
  datei: "Datei",
  pdf: "PDF",
};
const IS_WORDS: Record<string, string> = {
  pinned: "gemerkt",
  reminder: "mit Wiedervorlage",
  due: "fällig",
  link_broken: "Seite offline",
  link_changed: "Seite verändert",
};

const HAS_WORDS: Record<string, string> = {
  note: "hat Notiz",
  tags: "hat Tags",
  collections: "in einer Sammlung",
  links: "hat Verknüpfungen",
};

/** A filter as a short German phrase, e.g. "Art: PDF" or "nicht Seite: example.org". */
export function filterLabel(filter: QueryFilter): string {
  const text = (() => {
    switch (filter.name) {
      case "kind":
      case "mime":
        return `Art: ${KIND_WORDS[filter.value] ?? filter.value}`;
      case "tag":
        return `Tag: ${filter.value}`;
      case "collection":
        return `Sammlung: ${filter.value}`;
      case "site":
        return `Seite: ${filter.value}`;
      case "before":
        return `vor ${filter.value}`;
      case "after":
        return `ab ${filter.value}`;
      case "year":
        return `Zeitraum: ${filter.value}`;
      case "is":
        return IS_WORDS[filter.value] ?? filter.value;
      case "has":
        return HAS_WORDS[filter.value] ?? filter.value;
    }
  })();
  return filter.negated ? `nicht ${text}` : text;
}

/** The query without one filter's words; whitespace is tidied. */
export function withoutToken(query: string, token: string): string {
  const index = query.indexOf(token);
  if (index < 0) return query;
  return `${query.slice(0, index)} ${query.slice(index + token.length)}`
    .replace(/\s+/g, " ")
    .trim();
}

/** The query with a facet's word added, unless it is already there. */
export function withToken(query: string, token: string): string {
  if (!token) return query;
  const words = query.split(/\s+/);
  return words.includes(token) ? query : `${query.trim()} ${token}`.trim();
}

/** Recognised filters as removable chips, so a typed `art:pdf` visibly became a filter. */
export function QueryChips({
  filters,
  query,
  onQuery,
}: {
  filters: QueryFilter[];
  query: string;
  onQuery: (query: string) => void;
}) {
  if (filters.length === 0) return null;
  return (
    <ul class="query-chips" aria-label="Erkannte Filter">
      {filters.map((filter) => (
        <li key={filter.token}>
          <span>{filterLabel(filter)}</span>
          <button
            type="button"
            class="link"
            aria-label={`Filter „${filterLabel(filter)}“ entfernen`}
            onClick={() => onQuery(withoutToken(query, filter.token))}
          >
            ✕
          </button>
        </li>
      ))}
    </ul>
  );
}

const FACET_GROUPS: {
  key: keyof Omit<SearchFacets, "total" | "capped">;
  label: string;
}[] = [
  { key: "kind", label: "Art" },
  { key: "year", label: "Jahr" },
  { key: "tag", label: "Tag" },
  { key: "site", label: "Seite" },
];

function facetLabel(group: string, facet: Facet): string {
  return group === "kind"
    ? (KIND_WORDS[facet.value] ?? facet.value)
    : facet.value;
}

/** How the hits divide; a click narrows the search by adding the facet's word to the query. */
export function Facets({
  query,
  params,
  onQuery,
}: {
  query: string;
  params: Record<string, string>;
  onQuery: (query: string) => void;
}) {
  const [facets, setFacets] = useState<SearchFacets | null>(null);
  const key = JSON.stringify([query, params]);
  useEffect(() => {
    let current = true;
    setFacets(null);
    const zone = timeZone();
    api
      .facets({ ...params, q: query, ...(zone ? { tz: zone } : {}) })
      .then((result) => current && setFacets(result))
      .catch(() => current && setFacets(null));
    return () => {
      current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  if (!facets || facets.total === 0) return null;
  const groups = FACET_GROUPS.map((group) => ({
    ...group,
    // A facet that every hit shares narrows nothing.
    entries: facets[group.key].filter(
      (facet) => facet.token && facet.count < facets.total,
    ),
  })).filter((group) => group.entries.length > 0);
  if (groups.length === 0) return null;
  return (
    <section class="facets" aria-label="Treffer eingrenzen">
      {groups.map((group) => (
        <div class="facet-group" key={group.key}>
          <span class="facet-label">{group.label}</span>
          {group.entries.map((facet) => (
            <button
              type="button"
              class="facet"
              key={facet.token}
              onClick={() => onQuery(withToken(query, facet.token))}
            >
              {facetLabel(group.key, facet)}{" "}
              <span class="count">{facet.count}</span>
            </button>
          ))}
        </div>
      ))}
      {facets.capped && (
        <p class="hint">Gezählt über die neuesten {facets.total} Treffer.</p>
      )}
    </section>
  );
}

/** Saved searches as links above the search box, with saving and forgetting. */
export function SavedSearches({ query }: { query: string }) {
  const [saved, setSaved] = useState<SavedSearch[]>([]);
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const [status, setStatus] = useState<NoticeState | null>(null);
  const reload = () =>
    api
      .savedSearches()
      .then(setSaved)
      .catch(() => setSaved([]));
  useEffect(() => void reload(), []);
  useEffect(() => {
    setNaming(false);
    setStatus(null);
  }, [query]);

  const save = async (event: Event) => {
    event.preventDefault();
    try {
      await api.saveSearch(name.trim(), query);
      setNaming(false);
      setStatus({ tone: "success", text: `Gespeichert als „${name.trim()}“.` });
      await reload();
    } catch (failure: unknown) {
      const text =
        failure instanceof ApiError && failure.status === 409
          ? "Unter diesem Namen ist schon eine Suche gespeichert."
          : "Speichern fehlgeschlagen.";
      setStatus({ tone: "error", text });
    }
  };
  const forget = async (entry: SavedSearch) => {
    if (!confirm(`Gespeicherte Suche „${entry.name}“ entfernen?`)) return;
    try {
      await api.forgetSearch(entry.id);
      await reload();
    } catch {
      setStatus({ tone: "error", text: "Entfernen fehlgeschlagen." });
    }
  };
  const isSaved = saved.some((entry) => entry.query === query);

  return (
    <>
      {saved.length > 0 && (
        <nav class="saved-searches" aria-label="Gespeicherte Suchen">
          <ul>
            {saved.map((entry) => (
              <li key={entry.id}>
                <a
                  href={href({ ...FEED, query: entry.query })}
                  aria-current={entry.query === query ? "page" : undefined}
                  title={entry.query}
                >
                  {entry.name}
                </a>
                <button
                  type="button"
                  class="link"
                  aria-label={`Gespeicherte Suche „${entry.name}“ entfernen`}
                  onClick={() => void forget(entry)}
                >
                  ✕
                </button>
              </li>
            ))}
          </ul>
        </nav>
      )}
      {query && !isSaved && !naming && (
        <button
          type="button"
          class="link save-search"
          onClick={() => {
            setName(query.slice(0, 100));
            setNaming(true);
          }}
        >
          Suche speichern
        </button>
      )}
      {naming && (
        <form class="save-search" onSubmit={(event) => void save(event)}>
          <label>
            Name der Suche
            <input
              value={name}
              maxLength={100}
              required
              onInput={(event) =>
                setName((event.target as HTMLInputElement).value)
              }
            />
          </label>
          <button type="submit" disabled={!name.trim()}>
            Speichern
          </button>
          <button type="button" class="link" onClick={() => setNaming(false)}>
            Abbrechen
          </button>
        </form>
      )}
      {status && <Notice tone={status.tone}>{status.text}</Notice>}
    </>
  );
}

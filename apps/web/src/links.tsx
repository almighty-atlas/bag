import { useEffect, useRef, useState } from "preact/hooks";

import { ApiError, api, type ItemSummary, type LinkedItem } from "./api";
import { href } from "./app";
import { feedText } from "./feed-text";
import { kindLabel } from "./labels";
import { Notice, type NoticeState } from "./notice";

export const LINKS_PAGE = 100;
export const PICKER_RESULTS = 20;

const headline = (item: ItemSummary): string => feedText(item).headline;

/**
 * Neutral links of one item (ADR-0030): the linked items, a "Lösen" button with undo for each,
 * and a search panel to link several items at once. Every path works by keyboard and touch; no
 * dragging. The shown state changes only after the server confirmed it.
 */
export function ItemLinks({ id }: { id: string }) {
  const [linked, setLinked] = useState<LinkedItem[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState<NoticeState | null>(null);
  const [undo, setUndo] = useState<LinkedItem | null>(null);
  const [picking, setPicking] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);

  const load = async (offset: number) => {
    setLoading(true);
    try {
      const page = await api.links(id, { limit: String(LINKS_PAGE), offset: String(offset) });
      setLinked((old) => (offset > 0 ? [...old, ...page.items] : page.items));
      setNext(page.next_offset);
    } catch (failure: unknown) {
      setStatus({
        tone: "error",
        text: failure instanceof ApiError ? failure.message : "Verknüpfungen nicht geladen.",
      });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setLinked([]);
    setUndo(null);
    setStatus(null);
    setPicking(false);
    void load(0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  const remove = async (item: LinkedItem) => {
    try {
      await api.unlink(id, item.id);
      setLinked((old) => old.filter((entry) => entry.id !== item.id));
      setUndo(item);
      setStatus(null);
    } catch (failure: unknown) {
      setStatus({
        tone: "error",
        text: `Nicht gelöst: ${failure instanceof ApiError ? failure.message : "keine Antwort"}. Bitte erneut versuchen.`,
      });
    }
  };

  const restore = async () => {
    if (!undo) return;
    try {
      const again = await api.link(id, undo.id);
      setLinked((old) => [again, ...old.filter((entry) => entry.id !== again.id)]);
      setUndo(null);
    } catch {
      setStatus({ tone: "error", text: "Nicht wieder verknüpft. Bitte erneut versuchen." });
    }
  };

  const added = (items: LinkedItem[]) => {
    const ids = new Set(items.map((item) => item.id));
    setLinked((old) => [...items, ...old.filter((entry) => !ids.has(entry.id))]);
    setUndo(null);
  };

  const close = () => {
    setPicking(false);
    // Back to the button that opened the panel, so keyboard users keep their place.
    requestAnimationFrame(() => opener.current?.focus());
  };

  return (
    <section class="card links" aria-labelledby="links-heading">
      <h2 id="links-heading">Verknüpft</h2>
      {status && <Notice tone={status.tone}>{status.text}</Notice>}
      {undo && (
        <Notice tone="success">
          Verknüpfung mit „{headline(undo)}“ gelöst. Beide Einträge bleiben erhalten.{" "}
          <span class="notice-actions">
            <button type="button" class="link" onClick={() => void restore()}>
              Rückgängig
            </button>
          </span>
        </Notice>
      )}
      {linked.length === 0 && !loading && (
        <p class="hint">Noch nichts verknüpft. Verknüpfen ändert keinen der beiden Einträge.</p>
      )}
      {linked.length > 0 && (
        <ul class="link-list">
          {linked.map((item) => (
            <li key={item.id}>
              <a href={href({ name: "item", id: item.id })}>
                <span class="title">{headline(item)}</span>
                <span class="meta">{kindLabel(item.kind)}</span>
              </a>
              <button
                type="button"
                class="link"
                aria-label={`Verknüpfung mit „${headline(item)}“ lösen`}
                onClick={() => void remove(item)}
              >
                Lösen
              </button>
            </li>
          ))}
        </ul>
      )}
      {loading && <p>Lade…</p>}
      {next !== null && !loading && (
        <button type="button" class="link" onClick={() => void load(linked.length)}>
          Mehr laden
        </button>
      )}
      {picking ? (
        <LinkPicker id={id} linked={new Set(linked.map((item) => item.id))} onLinked={added} onClose={close} />
      ) : (
        <button type="button" class="secondary" ref={opener} onClick={() => setPicking(true)}>
          Verknüpfen…
        </button>
      )}
    </section>
  );
}

/** Search panel: find items, tick several, link them in one go. Escape or "Fertig" closes it. */
export function LinkPicker({
  id,
  linked,
  onLinked,
  onClose,
}: {
  id: string;
  linked: Set<string>;
  onLinked: (items: LinkedItem[]) => void;
  onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<ItemSummary[] | null>(null);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<NoticeState | null>(null);
  const box = useRef<HTMLInputElement>(null);

  useEffect(() => box.current?.focus(), []);

  // Escape closes the panel wherever focus is, also after a disabled button dropped it.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const find = async (event: Event) => {
    event.preventDefault();
    const q = query.trim();
    if (!q) return;
    setBusy(true);
    setStatus(null);
    try {
      const page = await api.search({ q, limit: String(PICKER_RESULTS) });
      setResults(page.results.filter((item) => item.id !== id));
    } catch (failure: unknown) {
      setStatus({ tone: "error", text: failure instanceof ApiError ? failure.message : "Suche fehlgeschlagen." });
    } finally {
      setBusy(false);
    }
  };

  const toggle = (other: string, on: boolean) =>
    setChosen((old) => {
      const copy = new Set(old);
      if (on) copy.add(other);
      else copy.delete(other);
      return copy;
    });

  const submit = async () => {
    setBusy(true);
    setStatus(null);
    const done: LinkedItem[] = [];
    const failed: string[] = [];
    // One request per item, in order; a failure keeps that item ticked for another try.
    for (const other of chosen) {
      try {
        done.push(await api.link(id, other));
      } catch {
        failed.push(other);
      }
    }
    if (done.length) onLinked(done);
    setChosen(new Set(failed));
    setBusy(false);
    // The button just used is disabled now when nothing is left ticked: keep the keyboard in
    // the panel, in the search box, ready for the next search.
    if (!failed.length) requestAnimationFrame(() => box.current?.focus());
    if (failed.length) {
      const names = (results ?? []).filter((item) => failed.includes(item.id)).map(headline);
      setStatus({
        tone: "error",
        text: `${done.length ? `${done.length} verknüpft. ` : ""}Nicht verknüpft: ${names.join(", ")}. Bitte erneut versuchen.`,
      });
    } else {
      setStatus({ tone: "success", text: `${done.length} verknüpft.` });
    }
  };

  return (
    <div class="link-picker" role="group" aria-labelledby="link-picker-heading">
      <h3 id="link-picker-heading">Einträge verknüpfen</h3>
      <form class="row" role="search" onSubmit={(event) => void find(event)}>
        <label class="grow">
          <span class="sr-only">Einträge suchen</span>
          <input
            ref={box}
            type="search"
            placeholder="Einträge suchen"
            value={query}
            onInput={(event) => setQuery((event.target as HTMLInputElement).value)}
          />
        </label>
        <button type="submit" disabled={busy}>
          Suchen
        </button>
      </form>
      {status && <Notice tone={status.tone}>{status.text}</Notice>}
      {results !== null && results.length === 0 && <p class="hint">Nichts gefunden.</p>}
      {results !== null && results.length > 0 && (
        <ul class="picker-results">
          {results.map((item) => {
            const already = linked.has(item.id);
            return (
              <li key={item.id}>
                <label>
                  <input
                    type="checkbox"
                    checked={already || chosen.has(item.id)}
                    disabled={already || busy}
                    onChange={(event) => toggle(item.id, (event.target as HTMLInputElement).checked)}
                  />
                  <span class="title">{headline(item)}</span>
                  <span class="meta">
                    {kindLabel(item.kind)}
                    {already && " · bereits verknüpft"}
                  </span>
                </label>
              </li>
            );
          })}
        </ul>
      )}
      <div class="row">
        <button type="button" disabled={busy || chosen.size === 0} onClick={() => void submit()}>
          {chosen.size > 0 ? `${chosen.size} verknüpfen` : "Verknüpfen"}
        </button>
        <button type="button" class="link" onClick={onClose}>
          Fertig
        </button>
      </div>
    </div>
  );
}

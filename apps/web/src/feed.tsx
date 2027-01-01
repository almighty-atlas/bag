import { useEffect, useRef, useState } from "preact/hooks";

import { ApiError, api, looksLikeUrl, organize, type NamedEntry, type QueryFilter } from "./api";
import { EMPTY_FILTERS, href, type Filters, type Route } from "./app";
import { canReadClipboard, clipboardFiles, inEditable, readClipboard } from "./clipboard";
import { isPending, mergeDetails, usePendingRefresh } from "./feed-refresh";
import { Icon } from "./icons";
import { ItemRow, KIND_ICON, type Row } from "./item-row";
import { kindLabel } from "./labels";
import { Notice, type NoticeState } from "./notice";
import { OUTBOX_SAVED_EVENT, apiSenders, drop, refused, send, stash } from "./outbox";
import { Outbox, PendingShares, DISCARD_CONFIRMATION } from "./pending";
import { DueReminders } from "./reminder";
import { MentionSuggest } from "./mentions";
import { CaptureKeys, uploadFiles, type PendingFile } from "./retry";
import { Facets, QueryChips, SavedSearches, timeZone } from "./search-tools";
import type { ShareDraft } from "./share";
import { BatchGoneError, MissingFilesError, discardBatch, remainingFiles, saveBatch, type ShareBatch } from "./share-store";


/** Query parameters for the API: dates become timezone-aware day boundaries. */
export function filterParams(filters: Filters): Record<string, string> {
  const params: Record<string, string> = {};
  if (filters.kind) params["kind"] = filters.kind;
  if (filters.tag) params["tag"] = filters.tag;
  if (filters.collection) params["collection"] = filters.collection;
  if (filters.from) params["from"] = new Date(`${filters.from}T00:00:00`).toISOString();
  if (filters.to) {
    const end = new Date(`${filters.to}T00:00:00`);
    end.setDate(end.getDate() + 1);
    params["to"] = end.toISOString();
  }
  return params;
}

/**
 * A server failure or timeout can happen after the item was stored, so the save is unconfirmed
 * and a retry (same capture ID) is the answer. Other statuses are clear refusals.
 */
export function outcomeUnknown(status: number): boolean {
  return status >= 500 || status === 408;
}

export const WAITING =
  "Keine Verbindung zum Server: wartet im Ausgangskorb auf diesem Gerät und wird automatisch gesendet.";

export const SIGNED_OUT =
  "Nicht gespeichert: Die Anmeldung ist abgelaufen. Wartet im Ausgangskorb und wird nach dem Anmelden gesendet.";

const signedOut = (failure: unknown) => failure instanceof ApiError && failure.status === 401;

/** Same breakpoint as the stylesheet's wide layout. */
function wideScreen(): boolean {
  return typeof matchMedia === "function" && matchMedia("(min-width: 720px)").matches;
}

/** What the capture form starts with: a pending share (stored batch) or only prefilled fields. */
export interface ShareInput {
  batch: ShareBatch | null;
  draft: ShareDraft;
}

export function Feed({ route, share }: { route: Route & { name: "feed" }; share: ShareInput | null }) {
  const [rows, setRows] = useState<Row[]>([]);
  const [next, setNext] = useState<string | number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState(route.query);
  const [loading, setLoading] = useState(false);
  const [recognised, setRecognised] = useState<QueryFilter[]>([]);
  const [names, setNames] = useState<{ tags: NamedEntry[]; collections: NamedEntry[] }>({ tags: [], collections: [] });
  const searchInput = useRef<HTMLInputElement>(null);
  const rowsRef = useRef(rows);
  rowsRef.current = rows;
  // Counts list replacements, so a refresh answer that began before one is not applied after it.
  const epoch = useRef(0);

  const load = async (append: boolean) => {
    if (!append) epoch.current += 1;
    setLoading(true);
    setError(null);
    try {
      const base: Record<string, string> = { limit: "20", ...filterParams(route.filters) };
      if (route.trashed) base["trashed"] = "true";
      if (route.query) {
        if (append && typeof next === "number") base["offset"] = String(next);
        const zone = timeZone();
        const page = await api.search({ ...base, q: route.query, ...(zone ? { tz: zone } : {}) });
        setRows((old) => (append ? [...old, ...page.results] : page.results));
        setNext(page.next_offset);
        setRecognised(page.filters ?? []);
      } else {
        setRecognised([]);
        if (append && typeof next === "string") base["cursor"] = next;
        const page = await api.items(base);
        setRows((old) => (append ? [...old, ...page.items] : page.items));
        setNext(page.next_cursor);
      }
    } catch (failure: unknown) {
      setError(failure instanceof ApiError ? failure.message : "Laden fehlgeschlagen.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setQuery(route.query);
    void load(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [route.query, route.trashed, href(route)]);

  useEffect(() => {
    Promise.all([organize.list("tag"), organize.list("collection")])
      .then(([tags, collections]) => setNames({ tags, collections }))
      .catch(() => setNames({ tags: [], collections: [] }));
    // "/" focuses the search box unless the user is already typing somewhere.
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (event.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(target?.tagName ?? "")) {
        event.preventDefault();
        searchInput.current?.focus();
      }
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, []);

  // The outbox sent waiting captures in the background: show them.
  useEffect(() => {
    const reload = () => void load(false);
    addEventListener(OUTBOX_SAVED_EVENT, reload);
    return () => removeEventListener(OUTBOX_SAVED_EVENT, reload);
  });

  const go = (changes: Partial<Route & { name: "feed" }>) => {
    location.hash = href({ ...route, ...changes });
  };

  const submitSearch = (event: Event) => {
    event.preventDefault();
    go({ query: query.trim() });
  };

  const { stalled, retry } = usePendingRefresh({
    ids: rows.filter((row) => isPending(row.processing_status)).map((row) => row.id),
    enabled: !route.trashed,
    fetchOne: api.item,
    epoch: () => epoch.current,
    apply: (details) => {
      if (mergeDetails(rowsRef.current, details) === rowsRef.current) return false;
      setRows((old) => mergeDetails(old, details));
      return true;
    },
  });

  const setFilter = (key: keyof Filters, value: string) => go({ filters: { ...route.filters, [key]: value } });
  const activeCount = Object.values(route.filters).filter(Boolean).length;
  const [filtersOpen, setFiltersOpen] = useState(() => activeCount > 0 || wideScreen());
  // A filter set from elsewhere (tag link, other route) opens the section; collapsing it by hand
  // stays possible until the filters change again.
  const filtersKey = JSON.stringify(route.filters);
  useEffect(() => {
    if (activeCount > 0) setFiltersOpen(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filtersKey]);

  return (
    <>
      {!route.trashed && <PendingShares exclude={share?.batch?.id ?? null} />}
      {!route.trashed && <Outbox />}
      {!route.trashed && <Capture onSaved={() => void load(false)} share={share} />}
      {!route.trashed && <CaptureFab />}
      <form class="search" onSubmit={submitSearch} role="search">
        <Icon name="search" />
        <input
          ref={searchInput}
          type="search"
          aria-label="Suchen"
          placeholder={route.trashed ? "Im Papierkorb suchen…" : "Suchen…"}
          value={query}
          onInput={(e) => setQuery((e.target as HTMLInputElement).value)}
        />
        <button type="submit" class="secondary">Suchen</button>
      </form>
      <div class="chips" role="group" aria-label="Art">
        {["", "text", "url", "image", "document", "file"].map((kind) => (
          <button
            type="button"
            class="chip"
            key={kind}
            aria-pressed={route.filters.kind === kind}
            onClick={() => setFilter("kind", kind)}
          >
            {kind ? <Icon name={KIND_ICON[kind]!} /> : null}
            {kind ? kindLabel(kind) : "Alle"}
          </button>
        ))}
      </div>
      {route.query && (
        <QueryChips filters={recognised} query={route.query} onQuery={(next) => go({ query: next })} />
      )}
      {!route.trashed && <SavedSearches query={route.query} />}
      {route.query && (
        <Facets
          query={route.query}
          params={{ ...filterParams(route.filters), ...(route.trashed ? { trashed: "true" } : {}) }}
          onQuery={(next) => go({ query: next })}
        />
      )}
      {/* Open on wide screens and whenever a filter is set; a phone keeps capture and search above the fold. */}
      <details class="filters" open={filtersOpen} onToggle={(e) => setFiltersOpen((e.currentTarget as HTMLDetailsElement).open)}>
        <summary>
          Filter{activeCount > 0 && <span class="badge">{activeCount} aktiv</span>}
        </summary>
        <div class="filter-grid">
          <label>
            Tag
            <select value={route.filters.tag} onChange={(e) => setFilter("tag", (e.target as HTMLSelectElement).value)}>
              <option value="">alle Tags</option>
              {names.tags.map((tag) => (
                <option value={tag.name} key={tag.id}>
                  {tag.name} ({tag.item_count})
                </option>
              ))}
            </select>
          </label>
          <label>
            Sammlung
            <select
              value={route.filters.collection}
              onChange={(e) => setFilter("collection", (e.target as HTMLSelectElement).value)}
            >
              <option value="">alle Sammlungen</option>
              {names.collections.map((collection) => (
                <option value={collection.name} key={collection.id}>
                  {collection.name} ({collection.item_count})
                </option>
              ))}
            </select>
          </label>
          <label>
            Erfasst von
            <input type="date" value={route.filters.from} onChange={(e) => setFilter("from", (e.target as HTMLInputElement).value)} />
          </label>
          <label>
            Erfasst bis
            <input type="date" value={route.filters.to} onChange={(e) => setFilter("to", (e.target as HTMLInputElement).value)} />
          </label>
          {activeCount > 0 && (
            <button type="button" class="link clear" onClick={() => go({ filters: EMPTY_FILTERS })}>
              Filter löschen
            </button>
          )}
          <p class="hint search-tip">
            Suchtipp: <code>Tasche OR "local RAG"</code> findet beide Begriffe; Anführungszeichen suchen eine
            Wortfolge. Filter direkt im Suchfeld: <code>art:pdf</code>, <code>tag:steuer</code>,{" "}
            <code>site:example.org</code>, <code>jahr:2025</code>, <code>vor:2026-03</code>, <code>nach:2025</code>,{" "}
            <code>ist:gemerkt</code>, <code>ist:fällig</code>, <code>hat:notiz</code>; ein <code>-</code> davor schließt aus.
          </p>
        </div>
      </details>
      {error && <Notice tone="error">{error}</Notice>}
      {stalled && (
        <p class="hint">
          Die automatische Aktualisierung ist pausiert.{" "}
          <button type="button" class="link" onClick={retry}>
            Jetzt aktualisieren
          </button>
        </p>
      )}
      {rows.length === 0 && !loading && (
        <p class="hint">{route.trashed ? "Der Papierkorb ist leer." : "Noch nichts in der Tasche."}</p>
      )}
      {!route.trashed && !route.query && activeCount === 0 && <DueReminders />}
      <ul class="items">
        {rows.map((row) => (
          <ItemRow
            key={row.id}
            row={row}
            route={route}
            trashed={route.trashed}
            onRestore={() => void api.restore(row.id).then(() => load(false))}
            onPinned={(pinnedAt) =>
              setRows((old) => old.map((entry) => (entry.id === row.id ? { ...entry, pinned_at: pinnedAt } : entry)))
            }
          />
        ))}
      </ul>
      {next !== null && (
        <button type="button" onClick={() => void load(true)} disabled={loading}>
          Mehr laden
        </button>
      )}
    </>
  );
}

/** Floating action button on phones: back to the capture field once it has scrolled away. */
function CaptureFab() {
  const [away, setAway] = useState(false);
  useEffect(() => {
    const onScroll = () => setAway(scrollY > 240);
    addEventListener("scroll", onScroll, { passive: true });
    return () => removeEventListener("scroll", onScroll);
  }, []);
  if (!away) return null;
  const focus = () => document.querySelector<HTMLTextAreaElement>(".capture textarea")?.focus();
  return (
    <button type="button" class="fab" aria-label="Neuer Eintrag" onClick={focus}>
      <Icon name="add" />
    </button>
  );
}

function Capture({ onSaved, share }: { onSaved: () => void; share: ShareInput | null }) {
  const batch = share?.batch ?? null;
  const [text, setText] = useState(share?.draft.content ?? "");
  const [pendingShare, setPendingShare] = useState(batch?.files.length ?? 0);
  const [note, setNote] = useState(share?.draft.note ?? "");
  // Shared titles and texts may span lines, which a single-line input would drop.
  const [multilineNote] = useState(() => Boolean(share?.draft.note.includes("\n")));
  const [status, setStatus] = useState<NoticeState | null>(null);
  const [busy, setBusy] = useState(false);
  const [pendingFiles, setPendingFiles] = useState<PendingFile[]>([]);
  const [keys] = useState(() => new CaptureKeys());
  const fileInput = useRef<HTMLInputElement>(null);

  // A file upload saves only the files and the note that went with them: text typed in the
  // field is not part of it and stays there for its own save.
  const finish = (duplicate: string | null, { keepText = false } = {}) => {
    setStatus({ tone: "success", text: duplicate ? "Gespeichert – war schon in der Tasche" : "Gespeichert" });
    if (!keepText) setText("");
    setNote("");
    onSaved();
  };

  // Only a server-confirmed save is a success; an unanswered request is a warning, a refusal an error.
  const fail = (failure: unknown, saved = 0) => {
    if (failure instanceof BatchGoneError) {
      setStatus({
        tone: "warning",
        text: "Dieser geteilte Inhalt ist nicht mehr offen: bereits gespeichert oder verworfen.",
      });
      return;
    }
    if (failure instanceof MissingFilesError) {
      setStatus({
        tone: "error",
        text: `${failure.names.join(", ")}: nicht mehr auf diesem Gerät vorhanden und nie gespeichert. Bitte erneut teilen; der geteilte Inhalt bleibt bis zum Verwerfen offen.`,
      });
      return;
    }
    const refused = failure instanceof ApiError && !outcomeUnknown(failure.status);
    // The notice itself already says "Fehler" or "Warnung"; the text only names the cause.
    const reason =
      failure instanceof ApiError && refused
        ? `Nicht gespeichert: ${failure.message.replace(/[.\s]+$/, "")}.`
        : failure instanceof ApiError
          ? `Speichern nicht bestätigt (HTTP ${failure.status}).`
          : "Speichern nicht bestätigt.";
    setStatus({
      tone: refused ? "error" : "warning",
      text: `${saved ? `${saved} Datei(en) gespeichert. ` : ""}${reason} Unverändert erneut speichern legt kein Duplikat an; geänderte Eingaben werden als neue Erfassung gespeichert.`,
    });
  };

  const save = async (event: Event) => {
    event.preventDefault();
    const content = text.trim();
    if (!content && !pendingShare) return;
    setBusy(true);
    try {
      const userNote = note.trim() || null;
      if (batch) {
        // The batch keeps its content and unconfirmed files in the cache until all of it is saved.
        const result = await saveBatch(batch, text, userNote, {
          text: api.captureText,
          url: api.captureUrl,
          file: api.captureFile,
        });
        setPendingShare(0);
        history.replaceState(null, "", "/#/");
        finish(result.duplicate);
        return;
      }
      const stored = await stash(text, userNote);
      if (stored) {
        // Kept on this device until the server confirms it (ADR-0035).
        try {
          finish((await send(stored, apiSenders)).duplicate);
        } catch (failure: unknown) {
          if (failure instanceof BatchGoneError) finish(null);
          else if (refused(failure)) {
            await drop(stored);
            fail(failure);
          } else {
            setText("");
            setNote("");
            setStatus(signedOut(failure) ? { tone: "error", text: SIGNED_OUT } : { tone: "warning", text: WAITING });
          }
        }
        return;
      }
      const isUrl = looksLikeUrl(content);
      const payload = isUrl ? ["url", content, userNote] : ["text", text, userNote];
      const key = keys.key(...payload);
      const result = isUrl ? await api.captureUrl(content, userNote, key) : await api.captureText(text, userNote, key);
      keys.confirm(...payload);
      finish(result.duplicate_of);
    } catch (failure: unknown) {
      if (batch) setPendingShare((await remainingFiles(batch)).length);
      fail(failure);
    } finally {
      setBusy(false);
    }
  };

  const discardShare = async () => {
    if (!batch || !confirm(DISCARD_CONFIRMATION)) return;
    await discardBatch(batch);
    location.hash = "#/";
  };

  const sendFiles = async (files: PendingFile[]) => {
    setBusy(true);
    try {
      const batch = await uploadFiles(files, keys, (file, fileNote, key) => api.captureFile(file, fileNote, key));
      // Replace the attempted entries by those still unconfirmed; other pending files stay listed.
      setPendingFiles((current) => [...current.filter((entry) => !files.includes(entry)), ...batch.pending]);
      if (batch.pending.length === 0) finish(null, { keepText: true });
      else {
        if (batch.saved) onSaved();
        fail(batch.error, batch.saved);
      }
    } finally {
      setBusy(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  };

  const upload = async (files: FileList | File[] | null) => {
    if (!files || files.length === 0) return;
    const fileNote = note.trim() || null;
    const direct: PendingFile[] = [];
    let saved = 0;
    let waiting = 0;
    let expired = false;
    const rejected: { name: string; failure: ApiError }[] = [];
    setBusy(true);
    try {
      for (const file of Array.from(files)) {
        // Each file is its own outbox entry, so one refusal never holds back the others.
        const stored = await stash("", fileNote, file);
        if (!stored) {
          direct.push({ file, note: fileNote });
          continue;
        }
        try {
          await send(stored, apiSenders);
          saved += 1;
        } catch (failure: unknown) {
          if (failure instanceof BatchGoneError) saved += 1;
          else if (refused(failure)) {
            await drop(stored);
            rejected.push({ name: file.name, failure });
          } else {
            waiting += 1;
            if (signedOut(failure)) expired = true;
          }
        }
      }
    } finally {
      setBusy(false);
      if (fileInput.current) fileInput.current.value = "";
    }
    if (direct.length > 0) {
      // No Cache Storage here: the direct upload with its in-page retry.
      if (saved > 0) onSaved();
      await sendFiles(direct);
      return;
    }
    if (rejected.length === 0 && waiting === 0) {
      finish(null, { keepText: true });
      return;
    }
    if (saved > 0) onSaved();
    if (waiting > 0) setNote("");
    const parts = [
      saved > 0 ? `${saved} Datei(en) gespeichert.` : "",
      ...rejected.map(({ name, failure }) => `${name}: nicht gespeichert: ${failure.message.replace(/[.\s]+$/, "")}.`),
      waiting > 0 ? `${waiting} Datei(en): ${expired ? SIGNED_OUT : WAITING}` : "",
    ];
    setStatus({ tone: rejected.length > 0 || expired ? "error" : "warning", text: parts.filter(Boolean).join(" ") });
  };

  const textArea = useRef<HTMLTextAreaElement>(null);
  // Pasted text is only placed in the form: saving it stays an explicit "In die Tasche".
  const pasteText = (pasted: string) => {
    setText((current) => (current.trim() ? `${current.replace(/\s+$/, "")}\n${pasted}` : pasted));
    textArea.current?.focus();
    setStatus({ tone: "warning", text: "Eingefügt, noch nicht gespeichert. „In die Tasche“ speichert es." });
  };

  // Ctrl+V / Cmd+V anywhere on the page outside a text field: files and images are saved like
  // a drop, text goes into the form.
  useEffect(() => {
    const onPaste = (event: ClipboardEvent) => {
      if (inEditable(event.target) || busy) return;
      const files = clipboardFiles(event.clipboardData);
      const pasted = event.clipboardData?.getData("text/plain") ?? "";
      if (files.length === 0 && !pasted.trim()) return;
      event.preventDefault();
      if (files.length > 0) void upload(files);
      else pasteText(pasted);
    };
    document.addEventListener("paste", onPaste);
    return () => document.removeEventListener("paste", onPaste);
  });

  const pasteFromClipboard = async () => {
    try {
      const content = await readClipboard();
      if (content === null) setStatus({ tone: "warning", text: "Die Zwischenablage ist leer." });
      else if ("files" in content) await upload(content.files);
      else pasteText(content.text);
    } catch {
      setStatus({
        tone: "error",
        text: "Kein Zugriff auf die Zwischenablage. Bitte mit Strg+V (⌘V) oder lange tippen → Einfügen in das Textfeld einfügen.",
      });
    }
  };

  return (
    <form
      class="card capture"
      onSubmit={save}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        void upload(e.dataTransfer?.files ?? null);
      }}
    >
      <textarea
        ref={textArea}
        aria-label="Text, Link oder Gedanken"
        placeholder="Text, Link oder Gedanken hier ablegen… (Bilder und Dateien einfügen oder hierher ziehen)"
        onPaste={(e) => {
          // A pasted image or file is saved right away; pasted text stays plain typing.
          const files = clipboardFiles(e.clipboardData);
          if (files.length === 0) return;
          e.preventDefault();
          void upload(files);
        }}
        value={text}
        rows={3}
        onInput={(e) => setText((e.target as HTMLTextAreaElement).value)}
      />
      <MentionSuggest field={textArea} value={text} onChange={setText} />
      {multilineNote ? (
        <textarea
          aria-label="Ein Gedanke dazu (optional)"
          placeholder="Ein Gedanke dazu (optional)"
          value={note}
          rows={3}
          onInput={(e) => setNote((e.target as HTMLTextAreaElement).value)}
        />
      ) : (
        <input
          aria-label="Ein Gedanke dazu (optional)"
          placeholder="Ein Gedanke dazu (optional)"
          value={note}
          onInput={(e) => setNote((e.target as HTMLInputElement).value)}
        />
      )}
      <div class="row actions">
        {/* The native control is hidden but stays focusable; the label is the visible, touch-sized button. */}
        <label class="button file-button">
          <input
            ref={fileInput}
            type="file"
            multiple
            class="sr-only"
            onChange={(e) => void upload((e.target as HTMLInputElement).files)}
          />
          <Icon name="attach" /> Dateien hochladen
        </label>
        {canReadClipboard() && (
          <button type="button" class="secondary" disabled={busy} onClick={() => void pasteFromClipboard()}>
            <Icon name="paste" /> Einfügen
          </button>
        )}
        <button type="submit" disabled={busy || (!text.trim() && !pendingShare)}>
          In die Tasche
        </button>
      </div>
      {batch && (
        <p class="hint">
          Geteilter Inhalt, noch nicht gespeichert
          {pendingShare > 0 && <>: {pendingShare} Datei(en) warten</>}. Optional einen Gedanken ergänzen, dann „In die
          Tasche“.{" "}
          <button type="button" class="link" disabled={busy} onClick={() => void discardShare()}>
            Verwerfen
          </button>
        </p>
      )}
      {pendingFiles.length > 0 && (
        <Notice tone="warning">
          {pendingFiles.length} Datei(en) nicht bestätigt: {pendingFiles.map(({ file }) => file.name).join(", ")}.{" "}
          <span class="notice-actions">
            <button type="button" disabled={busy} onClick={() => void sendFiles(pendingFiles)}>
              Erneut versuchen
            </button>
            <button type="button" class="link" disabled={busy} onClick={() => setPendingFiles([])}>
              Verwerfen
            </button>
          </span>
        </Notice>
      )}
      {status && <Notice tone={status.tone}>{status.text}</Notice>}
    </form>
  );
}

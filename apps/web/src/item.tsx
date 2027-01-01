import { useEffect, useRef, useState } from "preact/hooks";

import { ItemActions } from "./actions";
import {
  ApiError,
  api,
  archiveUrl,
  contentUrl,
  snapshotUrl,
  type ItemDetail,
  type ProcessingRun,
} from "./api";
import {
  itemStatusLabel,
  kindLabel,
  languageLabel,
  linkCheckNotice,
  processorLabel,
  recognisedLabel,
  runStatusLabel,
  sourceLabel,
} from "./labels";
import { LinkCard, titleSource } from "./link-card";
import { ItemLinks } from "./links";
import { Notice } from "./notice";
import { MentionSuggest, MentionText, MentionedIn } from "./mentions";
import { PageView } from "./page-view";
import { ReminderControl } from "./reminder";
import { Thumbnail, previewState, thumbnailAlt } from "./thumbnail";

/** A preview that is still being made is looked up again a few times, then left to a reload. */
export const PREVIEW_POLL_MS = 4000;
export const PREVIEW_POLL_LIMIT = 15;

/** Snapshot HTML with a policy that blocks every network load and script before the page's own head. */
export function sandboxedDocument(html: string): string {
  const policy =
    "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:\">";
  const base = '<base target="_blank">';
  const headMatch = /<head[^>]*>/i.exec(html);
  if (headMatch) {
    const at = headMatch.index + headMatch[0].length;
    return html.slice(0, at) + policy + base + html.slice(at);
  }
  return policy + base + html;
}

export function ItemView({
  id,
  page = null,
  query = "",
}: {
  id: string;
  page?: number | null;
  query?: string;
}) {
  const [item, setItem] = useState<ItemDetail | null>(null);
  const [runs, setRuns] = useState<ProcessingRun[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const noteField = useRef<HTMLTextAreaElement>(null);
  const [title, setTitle] = useState("");
  const [tags, setTags] = useState("");
  const [collections, setCollections] = useState("");
  const [language, setLanguage] = useState("");
  const [saving, setSaving] = useState(false);
  const [preview, setPreview] = useState<string | null>(null);

  const [previewOf, setPreviewOf] = useState<"snapshot" | "archive">(
    "snapshot",
  );

  /** Shows (or closes) the snapshot or the archive in the sandboxed preview. */
  const loadPreview = async (of: "snapshot" | "archive" = "snapshot") => {
    if (preview !== null && previewOf === of) {
      setPreview(null);
      return;
    }
    try {
      const response = await fetch(
        of === "archive" ? archiveUrl(id) : snapshotUrl(id),
        {
          credentials: "same-origin",
        },
      );
      if (!response.ok) throw new Error(String(response.status));
      setPreview(sandboxedDocument(await response.text()));
      setPreviewOf(of);
    } catch {
      setError(
        of === "archive"
          ? "Archiv konnte nicht geladen werden."
          : "Snapshot konnte nicht geladen werden.",
      );
    }
  };

  const load = async () => {
    try {
      const [detail, processing] = await Promise.all([
        api.item(id),
        api.processing(id),
      ]);
      setItem(detail);
      setRuns(processing);
      setNote(detail.user_note ?? "");
      setTitle(detail.title ?? "");
      setTags(detail.tags.join(", "));
      setCollections(detail.collections.join(", "));
      setLanguage(detail.language ?? "");
    } catch (failure: unknown) {
      setError(
        failure instanceof ApiError && failure.status === 404
          ? "Dieses Element gibt es nicht oder es liegt im Papierkorb."
          : "Laden fehlgeschlagen.",
      );
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  const thumbnailRun = runs.find((run) => run.processor === "thumbnail");
  const imageState = item ? previewState(item, { run: thumbnailRun }) : "none";

  useEffect(() => {
    if (imageState !== "pending") return;
    let current = true;
    let polls = 0;
    const timer = setInterval(() => {
      polls += 1;
      if (polls >= PREVIEW_POLL_LIMIT) clearInterval(timer);
      // Only the preview's inputs change: the edit form keeps whatever is being typed.
      Promise.all([api.item(id), api.processing(id)])
        .then(([detail, processing]) => {
          if (!current) return;
          setRuns(processing);
          setItem(
            (old) =>
              old && {
                ...old,
                thumbnail_available: detail.thumbnail_available,
                processing_status: detail.processing_status,
              },
          );
        })
        .catch(() => undefined);
    }, PREVIEW_POLL_MS);
    return () => {
      current = false;
      clearInterval(timer);
    };
  }, [imageState, id]);

  if (error) return <Notice tone="error">{error}</Notice>;
  if (!item) return <p>Lade…</p>;

  const save = async (event: Event) => {
    event.preventDefault();
    setSaving(true);
    try {
      const names = (value: string) =>
        value
          .split(",")
          .map((name) => name.trim())
          .filter(Boolean);
      const patch: Parameters<typeof api.update>[1] = {
        title: title.trim() || null,
        user_note: note.trim() || null,
        tags: names(tags),
        collections: names(collections),
      };
      // Only send the language when the user changed it: a value marks a user choice.
      if (language !== (item.language ?? "")) {
        patch.language =
          language === "de" || language === "en" ? language : null;
      }
      const updated = await api.update(id, patch);
      setItem(updated);
      setLanguage(updated.language ?? "");
    } catch (failure: unknown) {
      setError(
        failure instanceof ApiError
          ? failure.message
          : "Speichern fehlgeschlagen.",
      );
    } finally {
      setSaving(false);
    }
  };

  const titleHint = titleSource(item.field_sources?.title);

  const trash = async () => {
    await api.trash(id);
    location.hash = "#/";
  };

  return (
    <article class="detail">
      <p class="meta">
        {kindLabel(item.kind)} · erfasst{" "}
        {new Date(item.captured_at).toLocaleString()} ·{" "}
        {itemStatusLabel(item.processing_status)}
        {item.language && <> · Sprache {languageLabel(item.language)}</>}
        {sourceLabel(item.source) && <> · {sourceLabel(item.source)}</>}
      </p>
      <ItemActions
        item={item}
        onPinned={(pinnedAt) =>
          setItem((old) => old && { ...old, pinned_at: pinnedAt })
        }
      />
      {imageState !== "none" && (
        <div class="detail-preview">
          <Thumbnail
            key={item.id}
            id={item.id}
            alt={thumbnailAlt(item)}
            state={imageState}
            variant="detail"
            reason={thumbnailRun?.skip_reason}
          />
        </div>
      )}
      {item.kind === "url" && item.link && (
        <LinkCard link={item.link} saved={item.content} />
      )}
      {item.mail && (
        <section class="card mail-card">
          <h2>E-Mail</h2>
          <dl>
            {item.mail.sender && (
              <>
                <dt>Von</dt>
                <dd>
                  {item.mail.sender_name
                    ? `${item.mail.sender_name} <${item.mail.sender}>`
                    : item.mail.sender}
                </dd>
              </>
            )}
            {item.mail.recipients.length > 0 && (
              <>
                <dt>An</dt>
                <dd>{item.mail.recipients.join(", ")}</dd>
              </>
            )}
            {item.mail.subject && (
              <>
                <dt>Betreff</dt>
                <dd>{item.mail.subject}</dd>
              </>
            )}
            {item.mail.date && (
              <>
                <dt>Gesendet</dt>
                <dd>{new Date(item.mail.date).toLocaleString()}</dd>
              </>
            )}
            {item.mail.attachments.length > 0 && (
              <>
                <dt>Anhänge</dt>
                <dd>
                  {item.mail.attachments.join(", ")} (als eigene, verknüpfte
                  Einträge)
                </dd>
              </>
            )}
          </dl>
          <div class="row">
            {item.mail.html && (
              <button
                type="button"
                onClick={() => void loadPreview("snapshot")}
              >
                {preview !== null && previewOf === "snapshot"
                  ? "HTML-Ansicht schließen"
                  : "HTML-Ansicht (ohne Bilder aus dem Netz)"}
              </button>
            )}
            <a class="button" href={contentUrl(id)} download>
              Original (.eml) herunterladen
            </a>
          </div>
        </section>
      )}
      {item.kind === "url" && linkCheckNotice(item.link_check) && (
        <section class="card link-notice" role="status">
          <p>{linkCheckNotice(item.link_check)}</p>
          {item.mime_type === "text/html" && preview === null && (
            <button
              type="button"
              onClick={() =>
                void loadPreview(item.archive ? "archive" : "snapshot")
              }
            >
              Archivierte Fassung anzeigen
            </button>
          )}
          {item.mime_type && item.mime_type !== "text/html" && (
            <a class="button" href={snapshotUrl(id)} download>
              Archivierte Fassung herunterladen
            </a>
          )}
        </section>
      )}
      <form class="card" onSubmit={save}>
        <label>
          Titel
          <input
            value={title}
            aria-describedby={titleHint ? "title-source" : undefined}
            onInput={(e) => setTitle((e.target as HTMLInputElement).value)}
          />
        </label>
        {titleHint && (
          <p class="hint" id="title-source">
            {titleHint}
          </p>
        )}
        <label>
          Gedanke
          <textarea
            ref={noteField}
            rows={2}
            value={note}
            onInput={(e) => setNote((e.target as HTMLTextAreaElement).value)}
          />
        </label>
        <MentionSuggest
          field={noteField}
          value={note}
          onChange={setNote}
          exclude={id}
        />
        <p class="hint">
          <code>[[</code> erwähnt einen anderen Eintrag; er zeigt dann „Erwähnt
          in“.
        </p>
        <label>
          Tags (durch Komma getrennt)
          <input
            value={tags}
            onInput={(e) => setTags((e.target as HTMLInputElement).value)}
          />
        </label>
        <label>
          Sammlungen (durch Komma getrennt)
          <input
            value={collections}
            onInput={(e) =>
              setCollections((e.target as HTMLInputElement).value)
            }
          />
        </label>
        <label>
          Sprache für die Suche
          <select
            value={language}
            onChange={(e) => setLanguage((e.target as HTMLSelectElement).value)}
          >
            <option value="">automatisch erkennen</option>
            <option value="de">Deutsch</option>
            <option value="en">Englisch</option>
          </select>
        </label>
        <div class="row">
          <button type="submit" disabled={saving}>
            Speichern
          </button>
          {item.kind === "url" && item.mime_type && (
            <a class="button" href={snapshotUrl(id)} download>
              Snapshot herunterladen
            </a>
          )}
          {item.kind === "url" && item.mime_type === "text/html" && (
            <button type="button" onClick={() => void loadPreview("snapshot")}>
              {preview !== null && previewOf === "snapshot"
                ? "Vorschau schließen"
                : "Vorschau anzeigen"}
            </button>
          )}
          {item.kind === "url" && item.archive && (
            <button type="button" onClick={() => void loadPreview("archive")}>
              {preview !== null && previewOf === "archive"
                ? "Archiv schließen"
                : "Archiv ansehen"}
            </button>
          )}
          {item.kind === "url" && item.archive && (
            <a class="button" href={archiveUrl(id)} download>
              Archiv herunterladen
            </a>
          )}
          <button type="button" class="danger" onClick={() => void trash()}>
            In den Papierkorb
          </button>
        </div>
      </form>
      <ReminderControl
        id={item.id}
        remindAt={item.remind_at ?? null}
        onChanged={(remindAt) =>
          setItem((old) => old && { ...old, remind_at: remindAt })
        }
      />
      <MentionedIn id={id} />
      <ItemLinks id={id} />
      {preview !== null && (
        <section class="card">
          <h2>
            {previewOf === "archive"
              ? "Archiv mit Bildern und Stilen (ohne Skripte, ohne Netzwerk)"
              : "Snapshot (ohne Skripte, ohne Netzwerk)"}
          </h2>
          {/* No allow-* flags: scripts, forms, same-origin access and navigation are all off. */}
          <iframe
            class="preview"
            sandbox=""
            srcdoc={preview}
            title="Gespeicherte Seite"
          />
        </section>
      )}
      {item.content && item.kind === "text" && (
        <section class="card">
          <h2>Original</h2>
          <pre class="original">
            <MentionText text={item.content} />
          </pre>
        </section>
      )}
      {page !== null && <PageView id={id} page={page} query={query} />}
      {page === null && item.extracted_text && item.kind !== "text" && (
        <section class="card">
          <h2>Extrahierter Text</h2>
          {recognisedLabel(item.recognised) && (
            <p class="muted">{recognisedLabel(item.recognised)}</p>
          )}
          <pre class="original">{item.extracted_text}</pre>
        </section>
      )}
      <details class="card processing">
        <summary>
          <h2>Verarbeitung</h2>
        </summary>
        <table class="stack" role="table">
          <tbody role="rowgroup">
            {runs.map((run) => (
              <tr key={run.processor} role="row">
                <td role="cell">{processorLabel(run.processor)}</td>
                <td class={`status-${run.status}`} role="cell">
                  {runStatusLabel(run.status)}
                </td>
                <td role="cell">{run.attempts}×</td>
                <td class="muted" role="cell">
                  {run.last_error ?? ""}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <button
          type="button"
          class="link"
          onClick={() => void api.reprocess(id).then(setRuns)}
        >
          Erneut verarbeiten
        </button>
      </details>
    </article>
  );
}

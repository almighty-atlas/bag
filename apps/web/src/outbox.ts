import { ApiError, api } from "./api";
import {
  BatchGoneError,
  MissingFilesError,
  discardBatch,
  filePath,
  listBatches,
  metaPath,
  openCache,
  refusedPath,
  saveBatch,
  type BatchSenders,
  type ShareBatch,
  type SharedFile,
} from "./share-store";

/**
 * Offline outbox for the capture form (ADR-0035). A form save becomes a batch in the
 * share store first, then is sent through `saveBatch`, so its capture IDs derive from the
 * batch and a resend after a reload replays them. Confirmed batches disappear; unanswered
 * ones wait and are resent; refused ones keep the server's reason until discarded.
 */

/** Fired on window whenever outbox entries are added, sent or discarded. */
export const OUTBOX_EVENT = "bag-outbox";
/** Fired on window after the outbox saved something, so lists can reload. */
export const OUTBOX_SAVED_EVENT = "bag-outbox-saved";

const changed = (saved = false) => {
  dispatchEvent(new Event(OUTBOX_EVENT));
  if (saved) dispatchEvent(new Event(OUTBOX_SAVED_EVENT));
};

/** A clear "no" from the server: unchanged, the request would never succeed. A 401 waits for a login. */
export function refused(failure: unknown): failure is ApiError {
  return failure instanceof ApiError && failure.status >= 400 && failure.status < 500 && ![401, 408].includes(failure.status);
}

/**
 * Stores one form save: text (with its note) or one file. Returns null when this browser
 * has no Cache Storage or storing failed; the caller then sends directly, unprotected.
 */
export async function stash(content: string, note: string | null, file: File | null = null): Promise<ShareBatch | null> {
  let cache: Cache | null;
  try {
    cache = await openCache();
  } catch {
    return null;
  }
  if (!cache) return null;
  const id = crypto.randomUUID();
  const files: SharedFile[] = file
    ? [{ id: crypto.randomUUID(), name: file.name || "datei", type: file.type || "application/octet-stream", size: file.size }]
    : [];
  const batch: ShareBatch = {
    id,
    created_at: new Date().toISOString(),
    url: [],
    title: [],
    text: [],
    files,
    form: { content, note },
  };
  const written: string[] = [];
  try {
    if (file && files[0]) {
      const path = filePath(id, files[0].id);
      written.push(path);
      await cache.put(path, new Response(file, { headers: { "Content-Type": files[0].type } }));
    }
    // The meta entry last: a batch without it was never stored.
    written.push(metaPath(id));
    await cache.put(metaPath(id), new Response(JSON.stringify(batch), { headers: { "Content-Type": "application/json" } }));
  } catch {
    await Promise.all(written.map((path) => cache.delete(path).catch(() => false)));
    return null;
  }
  changed();
  return batch;
}

/** The real API, for the form and the background sender. */
export const apiSenders: BatchSenders = { text: api.captureText, url: api.captureUrl, file: api.captureFile };

/** Sends one outbox entry; on success it is gone, on failure it stays and the error is thrown. */
export async function send(batch: ShareBatch, senders: BatchSenders): Promise<{ duplicate: string | null; saved: number }> {
  const form = batch.form ?? { content: "", note: null };
  try {
    const result = await saveBatch(batch, form.content, form.note, senders);
    changed();
    return result;
  } catch (failure: unknown) {
    changed();
    throw failure;
  }
}

/** Removes an entry, e.g. after a refusal the user saw in the form. */
export async function drop(batch: ShareBatch): Promise<void> {
  await discardBatch(batch);
  changed();
}

export interface OutboxEntry {
  batch: ShareBatch;
  /** The server's reason when it refused this entry; it is then not sent automatically. */
  refusal: string | null;
}

export async function entries(): Promise<OutboxEntry[]> {
  const cache = await openCache().catch(() => null);
  if (!cache) return [];
  const batches = (await listBatches()).filter((batch) => batch.form !== undefined).reverse();
  return Promise.all(
    batches.map(async (batch) => {
      const marker = await cache.match(refusedPath(batch.id));
      return { batch, refusal: marker ? await marker.text() : null };
    }),
  );
}

/** Short label for an entry: its text, else its file name. */
export function describeEntry(batch: ShareBatch): string {
  const label = batch.form?.content.trim() || batch.files[0]?.name || "Erfassung";
  return label.length > 80 ? `${label.slice(0, 79)}…` : label;
}

let running: Promise<{ saved: number; waiting: number }> | null = null;

/**
 * Sends every waiting entry, oldest first. Stops at the first unanswered request (the
 * connection is probably gone); a refusal is recorded and the next entry is tried.
 * Concurrent calls share one run.
 */
export function flush(senders: BatchSenders): Promise<{ saved: number; waiting: number }> {
  running ??= (async () => {
    let saved = 0;
    const cache = await openCache().catch(() => null);
    if (!cache) return { saved, waiting: 0 };
    for (const entry of (await entries()).filter((candidate) => candidate.refusal === null)) {
      try {
        await send(entry.batch, senders);
        saved += 1;
      } catch (failure: unknown) {
        if (failure instanceof BatchGoneError) continue;
        if (failure instanceof MissingFilesError) {
          await cache.put(refusedPath(entry.batch.id), new Response("Die Datei ist auf diesem Gerät nicht mehr vorhanden."));
          changed();
          continue;
        }
        if (refused(failure)) {
          await cache.put(refusedPath(entry.batch.id), new Response(failure.message || `HTTP ${failure.status}`));
          changed();
          continue;
        }
        break;
      }
    }
    const waiting = (await entries()).filter((entry) => entry.refusal === null).length;
    if (saved > 0) changed(true);
    return { saved, waiting };
  })().finally(() => {
    running = null;
  });
  return running;
}

/** Interval between automatic resends while entries wait. */
export const RESEND_MS = 30_000;

/**
 * Quick retries after a send that left entries waiting, before the RESEND_MS rhythm: a
 * connection that is back a moment after the app opened (no `online` event follows, since
 * the browser was already online) should not leave a capture waiting half a minute.
 */
export const QUICK_RETRY_MS = [2_000, 5_000, 10_000] as const;

/**
 * Sends waiting entries now, when the browser comes back online, and every RESEND_MS; after
 * a send that left entries waiting, also after each QUICK_RETRY_MS delay. Returns the
 * cleanup. Errors never escape: an entry that cannot be sent just waits.
 */
export function startSender(senders: BatchSenders, quickRetries: readonly number[] = QUICK_RETRY_MS): () => void {
  let quick: ReturnType<typeof setTimeout> | undefined;
  let retries = 0;
  let stopped = false;
  const run = () => {
    clearTimeout(quick);
    void flush(senders).then(
      ({ waiting }) => {
        if (stopped) return;
        if (waiting === 0) retries = 0;
        else if (retries < quickRetries.length) quick = setTimeout(run, quickRetries[retries++]);
      },
      () => undefined,
    );
  };
  run();
  addEventListener("online", run);
  const timer = setInterval(run, RESEND_MS);
  return () => {
    stopped = true;
    removeEventListener("online", run);
    clearInterval(timer);
    clearTimeout(quick);
  };
}

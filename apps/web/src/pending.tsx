import { useEffect, useState } from "preact/hooks";

import { href } from "./app";
import { OUTBOX_EVENT, apiSenders, describeEntry, drop, entries, flush, type OutboxEntry } from "./outbox";
import { describeBatch, discardBatch, listBatches, missingFiles, remainingFiles, type ShareBatch } from "./share-store";

export const DISCARD_CONFIRMATION =
  "Diesen geteilten Inhalt endgültig verwerfen? Er wurde noch nicht in der Tasche gespeichert.";

/** Shared content that reached this device but is not saved yet; nothing leaves the list unasked. */
export function PendingShares({ exclude }: { exclude: string | null }) {
  const [batches, setBatches] = useState<(ShareBatch & { open: number; lost: number })[]>([]);

  const refresh = async () => {
    // Form saves are outbox entries with their own list below.
    const listed = (await listBatches()).filter((batch) => !batch.form);
    const counts = await Promise.all(
      listed.map(async (batch) => [(await remainingFiles(batch)).length, (await missingFiles(batch)).length] as const),
    );
    setBatches(listed.map((batch, index) => ({ ...batch, open: counts[index]?.[0] ?? 0, lost: counts[index]?.[1] ?? 0 })));
  };

  useEffect(() => {
    void refresh().catch(() => setBatches([]));
  }, []);

  const discard = async (batch: ShareBatch) => {
    if (!confirm(DISCARD_CONFIRMATION)) return;
    await discardBatch(batch);
    await refresh();
  };

  const shown = batches.filter((batch) => batch.id !== exclude);
  if (shown.length === 0) return null;
  return (
    <section class="card pending" aria-label="Offene geteilte Inhalte">
      <h2>Noch nicht gespeichert ({shown.length})</h2>
      <ul>
        {shown.map((batch) => (
          <li key={batch.id}>
            <span>
              {describeBatch(batch)}
              {batch.open > 0 && <> · {batch.open} Datei(en)</>}
              {batch.lost > 0 && <> · {batch.lost} nicht mehr vorhanden</>}
              <span class="muted"> · {new Date(batch.created_at).toLocaleString()}</span>
            </span>{" "}
            <a class="button" href={href({ name: "share", batch: batch.id, payload: { url: [], title: [], text: [] } })}>
              Öffnen und speichern
            </a>{" "}
            <button type="button" class="link" onClick={() => void discard(batch)}>
              Verwerfen
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export const OUTBOX_DISCARD_CONFIRMATION =
  "Diese Erfassung endgültig verwerfen? Sie wurde noch nicht in der Tasche gespeichert.";

/** Form saves waiting for the server (ADR-0035): counted, resendable, discarded only on request. */
export function Outbox() {
  const [list, setList] = useState<OutboxEntry[]>([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const refresh = () => void entries().then(setList, () => setList([]));
    refresh();
    addEventListener(OUTBOX_EVENT, refresh);
    return () => removeEventListener(OUTBOX_EVENT, refresh);
  }, []);

  const sendNow = async () => {
    setBusy(true);
    try {
      await flush(apiSenders);
    } finally {
      setBusy(false);
    }
  };

  const discard = async (entry: OutboxEntry) => {
    if (!confirm(OUTBOX_DISCARD_CONFIRMATION)) return;
    await drop(entry.batch);
  };

  if (list.length === 0) return null;
  const waiting = list.filter((entry) => entry.refusal === null).length;
  return (
    <section class="card pending outbox" aria-label="Ausgangskorb" aria-live="polite">
      <h2>
        {waiting > 0 ? `${waiting} ${waiting === 1 ? "wartet" : "warten"} auf Verbindung` : "Ausgangskorb"}
        {list.length > waiting && ` · ${list.length - waiting} abgelehnt`}
      </h2>
      <ul>
        {list.map((entry) => (
          <li key={entry.batch.id}>
            <span>
              {describeEntry(entry.batch)}
              <span class="muted"> · {new Date(entry.batch.created_at).toLocaleString()}</span>
              {entry.refusal !== null && <span class="error-text"> · Abgelehnt: {entry.refusal}</span>}
            </span>
            <button type="button" class="link" onClick={() => void discard(entry)}>
              Verwerfen
            </button>
          </li>
        ))}
      </ul>
      {waiting > 0 && (
        <button type="button" class="secondary" disabled={busy} onClick={() => void sendNow()}>
          Jetzt senden
        </button>
      )}
    </section>
  );
}

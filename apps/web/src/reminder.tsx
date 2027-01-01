import { useEffect, useState } from "preact/hooks";

import { ApiError, api } from "./api";
import { href } from "./app";
import { feedText, type FeedItem } from "./feed-text";
import { Notice, type NoticeState } from "./notice";

/** Reminders point at a local morning, so "in 2 Wochen" does not wake anyone at midnight. */
export const REMINDER_HOUR = 8;

export type ReminderChoice = "tomorrow" | "week" | "two-weeks" | "month";

export const CHOICES: [ReminderChoice, string][] = [
  ["tomorrow", "Morgen"],
  ["week", "In 1 Woche"],
  ["two-weeks", "In 2 Wochen"],
  ["month", "In 1 Monat"],
];

/** The local morning a choice points to, counted from `now` (ADR-0045). */
export function reminderTime(choice: ReminderChoice, now: Date = new Date()): Date {
  const day = new Date(now.getFullYear(), now.getMonth(), now.getDate(), REMINDER_HOUR);
  if (choice === "tomorrow") day.setDate(day.getDate() + 1);
  else if (choice === "week") day.setDate(day.getDate() + 7);
  else if (choice === "two-weeks") day.setDate(day.getDate() + 14);
  else {
    // The same day next month, or its last day: 31 January becomes 28 or 29 February.
    const last = new Date(now.getFullYear(), now.getMonth() + 2, 0).getDate();
    day.setDate(1);
    day.setMonth(day.getMonth() + 1);
    day.setDate(Math.min(now.getDate(), last));
  }
  return day;
}

/** A date input's value ("2027-03-01") as that local morning; null when it is no real date. */
export function dateReminder(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return null;
  const [year, month, day] = [Number(match[1]), Number(match[2]), Number(match[3])];
  const date = new Date(year, month - 1, day, REMINDER_HOUR);
  return date.getMonth() === month - 1 && date.getDate() === day ? date : null;
}

/** "fällig" once the time has passed, else the day, e.g. "am 1. März 2027". */
export function reminderLabel(remindAt: string, now: Date = new Date()): string {
  const when = new Date(remindAt);
  if (when.getTime() <= now.getTime()) return "fällig";
  return `am ${when.toLocaleDateString("de-DE", { day: "numeric", month: "long", year: "numeric" })}`;
}

/** Set, move or finish the reminder of one item; the shown state follows the server's answer. */
export function ReminderControl({
  id,
  remindAt,
  onChanged,
}: {
  id: string;
  remindAt: string | null;
  onChanged: (remindAt: string | null) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [date, setDate] = useState("");
  const [status, setStatus] = useState<NoticeState | null>(null);

  const save = async (at: Date | null) => {
    setBusy(true);
    setStatus(null);
    try {
      const updated = at ? await api.remind(id, at.toISOString()) : await api.unremind(id);
      const next = updated.remind_at ?? null;
      onChanged(next);
      setDate("");
      setStatus({ tone: "success", text: next ? `Erinnerung ${reminderLabel(next)}.` : "Wiedervorlage erledigt." });
    } catch (failure: unknown) {
      setStatus({
        tone: "error",
        text: failure instanceof ApiError ? failure.message : "Nicht gespeichert. Bitte erneut versuchen.",
      });
    } finally {
      setBusy(false);
    }
  };

  const picked = dateReminder(date);
  return (
    <section class="card reminder" aria-labelledby="reminder-heading">
      <h2 id="reminder-heading">Wiedervorlage</h2>
      {remindAt ? (
        <p>
          <span aria-hidden="true">⏰</span> Erinnerung {reminderLabel(remindAt)}
          {reminderLabel(remindAt) !== "fällig" && <> ({new Date(remindAt).toLocaleString()})</>}
        </p>
      ) : (
        <p class="hint">Erinnere mich an diesen Eintrag. Fällige Einträge stehen oben im Feed.</p>
      )}
      <div class="reminder-choices">
        {CHOICES.map(([choice, label]) => (
          <button type="button" class="secondary" key={choice} disabled={busy} onClick={() => void save(reminderTime(choice))}>
            {label}
          </button>
        ))}
      </div>
      <form
        class="reminder-date"
        onSubmit={(event) => {
          event.preventDefault();
          if (picked) void save(picked);
        }}
      >
        <label>
          Am Tag{" "}
          <input type="date" value={date} onInput={(e) => setDate((e.target as HTMLInputElement).value)} />
        </label>
        <button type="submit" disabled={busy || !picked}>
          Erinnern
        </button>
        {remindAt && (
          <button type="button" class="link" disabled={busy} onClick={() => void save(null)}>
            Erledigt
          </button>
        )}
      </form>
      {status && <Notice tone={status.tone}>{status.text}</Notice>}
    </section>
  );
}

/**
 * Due reminders on top of the feed (ADR-0045): each with "Erledigt" and "In 1 Woche". Shows
 * nothing while none is due, and also when loading fails: the feed below stays the main thing.
 */
export function DueReminders() {
  const [rows, setRows] = useState<FeedItem[]>([]);
  const [status, setStatus] = useState<NoticeState | null>(null);

  useEffect(() => {
    let live = true;
    api
      .reminders({ due: "true", limit: "20" })
      .then((page) => live && setRows(Array.isArray(page.items) ? page.items : []))
      .catch(() => live && setRows([]));
    return () => {
      live = false;
    };
  }, []);

  const act = async (row: FeedItem, at: Date | null) => {
    try {
      if (at) await api.remind(row.id, at.toISOString());
      else await api.unremind(row.id);
      setRows((old) => old.filter((entry) => entry.id !== row.id));
      setStatus({ tone: "success", text: at ? `Verschoben: ${reminderLabel(at.toISOString())}.` : "Erledigt." });
    } catch {
      setStatus({ tone: "error", text: "Nicht gespeichert. Bitte erneut versuchen." });
    }
  };

  if (rows.length === 0 && !status) return null;
  return (
    <section class="card due" aria-labelledby="due-heading">
      <h2 id="due-heading">
        <span aria-hidden="true">⏰</span> Fällig
      </h2>
      {rows.length > 0 && (
        <ul class="due-list">
          {rows.map((row) => {
            const headline = feedText(row).headline;
            return (
              <li key={row.id}>
                <a href={href({ name: "item", id: row.id })}>{headline}</a>
                <span class="due-actions">
                  <button type="button" class="link" aria-label={`${headline}: erledigt`} onClick={() => void act(row, null)}>
                    Erledigt
                  </button>
                  <button
                    type="button"
                    class="link"
                    aria-label={`${headline}: in 1 Woche wieder`}
                    onClick={() => void act(row, reminderTime("week"))}
                  >
                    In 1 Woche
                  </button>
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {status && <Notice tone={status.tone}>{status.text}</Notice>}
    </section>
  );
}

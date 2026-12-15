import { useEffect, useState } from "preact/hooks";

import { ApiError, tokens, type ApiToken, type TokenScope } from "./api";
import { Notice } from "./notice";

/** Presets instead of free scope combinations: each one is a sentence a person can choose. */
export const ACCESS: { id: string; label: string; hint: string; scopes: TokenScope[] }[] = [
  {
    id: "capture",
    label: "Nur einstecken (empfohlen)",
    hint: "Für iPhone-Kurzbefehl, Browser-Erweiterung, Skripte: kann speichern, aber nichts lesen oder löschen.",
    scopes: ["capture"],
  },
  {
    id: "read",
    label: "Einstecken und lesen",
    hint: "Für die Kommandozeile oder einen Launcher: speichern, suchen, herunterladen; nichts ändern.",
    scopes: ["capture", "read"],
  },
  {
    id: "readonly",
    label: "Nur lesen",
    hint: "Für KI-Assistenten über „bagc mcp“: suchen und lesen, nichts speichern, ändern oder löschen.",
    scopes: ["read"],
  },
  {
    id: "all",
    label: "Voller Zugriff",
    hint: "Auch ändern, verknüpfen und löschen. Nur für Geräte, denen du ganz vertraust.",
    scopes: ["capture", "read", "write"],
  },
];

const SCOPE_LABELS: Record<TokenScope, string> = {
  capture: "einstecken",
  read: "lesen",
  write: "ändern",
};

export const scopeText = (scopes: TokenScope[]): string =>
  scopes.length === 3 ? "voller Zugriff" : scopes.map((scope) => SCOPE_LABELS[scope] ?? scope).join(" + ");

/** End of the chosen day in local time, as an ISO timestamp; empty input means no expiry. */
export const expiryFromDate = (value: string): string | null => {
  if (!value) return null;
  const [year, month, day] = value.split("-").map(Number);
  if (!year || !month || !day) return null;
  return new Date(year, month - 1, day, 23, 59, 59).toISOString();
};

const today = (): string => {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
};

/** Client tokens for scripts and devices; the secret is shown exactly once. */
export function Tokens() {
  const [rows, setRows] = useState<ApiToken[]>([]);
  const [name, setName] = useState("");
  const [access, setAccess] = useState(ACCESS[0]!.id);
  const [expires, setExpires] = useState("");
  const [fresh, setFresh] = useState<{ name: string; token: string; scopes: TokenScope[] } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = () =>
    tokens
      .list()
      .then(setRows)
      .catch((failure: unknown) =>
        setError(
          failure instanceof ApiError && failure.status === 403
            ? "Token lassen sich nur mit Passwort-Anmeldung verwalten."
            : "Laden fehlgeschlagen.",
        ),
      );

  useEffect(() => {
    void load();
  }, []);

  const create = async (event: Event) => {
    event.preventDefault();
    setError(null);
    const preset = ACCESS.find((entry) => entry.id === access) ?? ACCESS[0]!;
    try {
      const created = await tokens.create(name.trim(), preset.scopes, expiryFromDate(expires));
      setFresh({ name: created.name, token: created.token, scopes: created.scopes });
      setName("");
      setExpires("");
      await load();
    } catch (failure: unknown) {
      setError(failure instanceof ApiError ? failure.message : "Anlegen fehlgeschlagen.");
    }
  };

  const revoke = async (row: ApiToken) => {
    if (!confirm(`Token „${row.name}“ widerrufen? Clients damit verlieren sofort den Zugang.`)) return;
    await tokens.revoke(row.id);
    await load();
  };

  const expired = (row: ApiToken) => row.expires_at !== null && new Date(row.expires_at) <= new Date();

  return (
    <section>
      <h1>Client-Token</h1>
      <p class="hint">
        Ein Token pro Gerät oder Skript. Der Wert erscheint nur einmal; gespeichert wird nur sein Hash.
      </p>
      <form class="card" onSubmit={create}>
        <div class="row">
          <input
            aria-label="Name des Tokens"
            placeholder="Name, z. B. iPhone"
            value={name}
            onInput={(e) => setName((e.target as HTMLInputElement).value)}
            required
          />
        </div>
        <fieldset class="access">
          <legend>Was darf dieser Token?</legend>
          {ACCESS.map((entry) => (
            <label key={entry.id} class="choice">
              <input
                type="radio"
                name="access"
                value={entry.id}
                checked={access === entry.id}
                onChange={() => setAccess(entry.id)}
              />
              <span>
                <strong>{entry.label}</strong>
                <span class="hint">{entry.hint}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <div class="row">
          <label>
            Gültig bis (optional){" "}
            <input
              type="date"
              min={today()}
              value={expires}
              onInput={(e) => setExpires((e.target as HTMLInputElement).value)}
            />
          </label>
          <button type="submit" disabled={!name.trim()}>
            Token anlegen
          </button>
        </div>
        {fresh && (
          <Notice tone="success">
            Neuer Token „{fresh.name}“ ({scopeText(fresh.scopes)}), jetzt sicher speichern:{" "}
            <code class="secret">{fresh.token}</code>
          </Notice>
        )}
        {error && <Notice tone="error">{error}</Notice>}
      </form>
      <p class="hint">
        iPhone: Mit einem Token „Nur einstecken“ und dem Kurzbefehl „In die Tasche“ speicherst du aus dem
        Teilen-Menü jeder App. Anleitung: <code>clients/ios-shortcut/README.md</code> im Repository.
      </p>
      <table class="stack" role="table">
        <tbody role="rowgroup">
          {rows.map((row) => (
            <tr key={row.id} class={row.revoked_at || expired(row) ? "muted" : ""} role="row">
              <td role="cell">{row.name}</td>
              <td role="cell">{scopeText(row.scopes)}</td>
              <td role="cell">{new Date(row.created_at).toLocaleDateString()}</td>
              <td role="cell">
                {row.last_used_at ? `zuletzt ${new Date(row.last_used_at).toLocaleString()}` : "nie benutzt"}
              </td>
              <td role="cell">
                {row.expires_at
                  ? `${expired(row) ? "abgelaufen" : "gültig bis"} ${new Date(row.expires_at).toLocaleDateString()}`
                  : "unbefristet"}
              </td>
              <td role="cell">
                {row.revoked_at ? (
                  "widerrufen"
                ) : (
                  <button type="button" class="link" onClick={() => void revoke(row)}>
                    widerrufen
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

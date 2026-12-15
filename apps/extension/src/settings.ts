import type { Scope, Settings } from "./bag.js";

const KEYS = ["url", "token", "scopes"];

/** The saved connection, or null when the options were never completed. */
export async function loadSettings(): Promise<Settings | null> {
  const stored = await chrome.storage.local.get(KEYS);
  const { url, token, scopes } = stored;
  if (typeof url !== "string" || typeof token !== "string" || !url || !token) return null;
  const known = Array.isArray(scopes) ? scopes.filter((s): s is Scope => ["capture", "read", "write"].includes(s)) : [];
  return { url, token, scopes: known };
}

export async function saveSettings(settings: Settings): Promise<void> {
  await chrome.storage.local.set({ url: settings.url, token: settings.token, scopes: settings.scopes });
}

export async function clearSettings(): Promise<void> {
  await chrome.storage.local.remove(KEYS);
}

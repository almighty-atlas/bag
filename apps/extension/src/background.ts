import { Bag, BagError, execute, planFromMenu, planFromTab, type Plan, type Saved } from "./bag.js";
import { loadSettings } from "./settings.js";

/* Context menu, toolbar button and shortcut (Alt+Shift+B) all end in save(). */

const MENUS = [
  { id: "bag-page", title: "Seite in die Tasche", contexts: ["page"] },
  { id: "bag-link", title: "Link in die Tasche", contexts: ["link"] },
  { id: "bag-selection", title: "Auswahl in die Tasche", contexts: ["selection"] },
  { id: "bag-image", title: "Bild in die Tasche", contexts: ["image"] },
];

chrome.runtime.onInstalled.addListener(() => {
  void chrome.contextMenus.removeAll().then(() => {
    for (const menu of MENUS) chrome.contextMenus.create(menu);
  });
});

async function feedback(tabId: number | undefined, ok: boolean, title: string): Promise<void> {
  await chrome.action.setBadgeBackgroundColor({ ...(tabId === undefined ? {} : { tabId }), color: ok ? "#2e7d32" : "#b3261e" });
  await chrome.action.setBadgeText({ ...(tabId === undefined ? {} : { tabId }), text: ok ? "✓" : "!" });
  await chrome.action.setTitle({ ...(tabId === undefined ? {} : { tabId }), title });
  setTimeout(() => {
    void chrome.action.setBadgeText({ ...(tabId === undefined ? {} : { tabId }), text: "" });
    void chrome.action.setTitle({ ...(tabId === undefined ? {} : { tabId }), title: "In die Tasche" });
  }, 5000);
}

/** Downloads an image with the user's cookies, if the user allows the extension that site. */
async function loadImage(src: string): Promise<Blob | null> {
  const origins = [`${new URL(src).origin}/*`];
  let allowed = await chrome.permissions.contains({ origins });
  if (!allowed) allowed = await chrome.permissions.request({ origins }).catch(() => false);
  if (!allowed) return null;
  const response = await fetch(src, { credentials: "include" });
  return response.ok ? response.blob() : null;
}

export async function save(plan: Plan | null, tabId?: number): Promise<Saved | null> {
  const settings = await loadSettings();
  if (!settings) {
    await chrome.runtime.openOptionsPage();
    return null;
  }
  if (!plan) {
    await feedback(tabId, false, "Hier gibt es nichts zu speichern");
    return null;
  }
  try {
    const saved = await execute(plan, new Bag(settings), settings.scopes, loadImage);
    const text = saved.duplicate ? "Gespeichert – war schon in der Tasche" : "Gespeichert";
    await feedback(tabId, true, saved.linked ? `${text}, Zitat mit Seite verknüpft` : text);
    return saved;
  } catch (error: unknown) {
    const message = error instanceof BagError ? error.message : String(error);
    await feedback(tabId, false, `Nicht gespeichert: ${message}`);
    if (error instanceof BagError && error.status === 401) await chrome.runtime.openOptionsPage();
    return null;
  }
}

chrome.contextMenus.onClicked.addListener((info, tab) => {
  void save(planFromMenu(info, tab), tab?.id);
});

/** The selection in the tab; pages the extension may not script count as none. */
async function selectionIn(tabId: number | undefined): Promise<string> {
  if (tabId === undefined) return "";
  try {
    const [first] = await chrome.scripting.executeScript({ target: { tabId }, func: () => getSelection()?.toString() ?? "" });
    return typeof first?.result === "string" ? first.result : "";
  } catch {
    return "";
  }
}

chrome.action.onClicked.addListener((tab) => {
  void selectionIn(tab.id).then((selection) => save(planFromTab(tab, selection), tab.id));
});

// Lets the browser test drive a save without a context menu, which automation cannot click.
(globalThis as { bagSave?: typeof save }).bagSave = save;

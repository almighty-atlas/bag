import { Bag, BagError, normalizeUrl, originPattern } from "./bag.js";
import { clearSettings, loadSettings, saveSettings } from "./settings.js";

const form = document.getElementById("form") as HTMLFormElement;
const urlInput = document.getElementById("url") as HTMLInputElement;
const tokenInput = document.getElementById("token") as HTMLInputElement;
const status = document.getElementById("status") as HTMLElement;

const say = (tone: "error" | "success" | "", text: string) => {
  status.dataset["tone"] = tone;
  status.textContent = text;
};

const SCOPE_TEXT: Record<string, string> = { capture: "einstecken", read: "lesen", write: "ändern" };

void loadSettings().then((settings) => {
  if (!settings) return;
  urlInput.value = settings.url;
  say("", `Verbunden mit ${settings.url} (${settings.scopes.map((s) => SCOPE_TEXT[s] ?? s).join(", ")}).`);
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  void (async () => {
    let url: string;
    try {
      url = normalizeUrl(urlInput.value);
    } catch (error: unknown) {
      say("error", error instanceof Error ? error.message : "Ungültige Adresse");
      return;
    }
    // Only the Bag's own origin, asked for now, while the click still counts as a user gesture.
    const origins = [originPattern(url)];
    const granted = (await chrome.permissions.contains({ origins })) || (await chrome.permissions.request({ origins }));
    if (!granted) {
      say("error", "Ohne Zugriff auf diese Adresse kann die Erweiterung nicht speichern.");
      return;
    }
    const token = tokenInput.value.trim();
    try {
      const session = await new Bag({ url, token }).session();
      const scopes = session.scopes ?? ["capture", "read", "write"];
      if (!scopes.includes("capture")) {
        say("error", "Dieser Token darf nicht einstecken.");
        return;
      }
      await saveSettings({ url, token, scopes });
      tokenInput.value = "";
      say("success", `Gespeichert. Angemeldet als ${session.display_name}; der Token darf ${scopes.map((s) => SCOPE_TEXT[s] ?? s).join(", ")}.`);
    } catch (error: unknown) {
      say("error", error instanceof BagError && error.status === 401 ? "Token ungültig, widerrufen oder abgelaufen." : `Prüfung fehlgeschlagen: ${String(error instanceof Error ? error.message : error)}`);
    }
  })();
});

document.getElementById("forget")?.addEventListener("click", () => {
  void clearSettings().then(() => say("", "Token vergessen."));
});

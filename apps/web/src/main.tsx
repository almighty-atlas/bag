import { render } from "preact";

import "@fontsource-variable/google-sans-flex/wght.css";
import { App } from "./app";
import "./themes.css";
import "./styles.css";
import { applyTheme, storedTheme, tintStatusBar } from "./theme";

const root = document.getElementById("app");
if (root === null) {
  throw new Error("Missing #app root element");
}
applyTheme(storedTheme());
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", tintStatusBar);
render(<App />, root);

if ("serviceWorker" in navigator && import.meta.env.PROD) {
  navigator.serviceWorker.register("/sw.js").catch(() => {
    // Offline shell is a convenience; the app works without it.
  });
}

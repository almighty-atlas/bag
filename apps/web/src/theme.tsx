import { useState } from "preact/hooks";

import { Icon } from "./icons";

export const THEMES = {
  android: "Android", ios: "iOS", catppuccin: "Catppuccin",
  blau: "Blau", gruen: "Grün", petrol: "Petrol", koralle: "Koralle",
} as const;
export type Theme = keyof typeof THEMES;
const KEY = "bag-color";

const isTheme = (value: string | null): value is Theme => value !== null && Object.hasOwn(THEMES, value);

/** Without a choice: the platform's own colors on a phone, Catppuccin elsewhere. */
export function platformTheme(userAgent = navigator.userAgent, touchPoints = navigator.maxTouchPoints): Theme {
  // iPadOS calls itself a Mac; the touch screen gives it away.
  if (/iPhone|iPad|iPod/.test(userAgent) || (/Macintosh/.test(userAgent) && touchPoints > 1)) return "ios";
  return /Android/.test(userAgent) ? "android" : "catppuccin";
}

/** The color theme of this device; a blocked or missing storage means the platform default. */
export function storedTheme(): Theme {
  try {
    const value = localStorage.getItem(KEY);
    return isTheme(value) ? value : platformTheme();
  } catch {
    return platformTheme();
  }
}

export function applyTheme(theme: Theme): void {
  document.documentElement.dataset["theme"] = theme;
  tintStatusBar();
}

/** The phone's status bar takes the page background of the theme, in light and in dark. */
export function tintStatusBar(): void {
  const background = getComputedStyle(document.body).backgroundColor;
  for (const meta of document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]')) {
    meta.content = background;
  }
}

/** A native select laid over a navigation entry, so the phone shows its own picker. */
export function ThemeSwitch({ className }: { className: string }) {
  const [theme, setTheme] = useState(storedTheme);
  const choose = (value: string) => {
    if (!isTheme(value)) return;
    applyTheme(value);
    setTheme(value);
    try {
      localStorage.setItem(KEY, value);
    } catch {
      // Without storage the choice lasts until the reload.
    }
  };
  return (
    <span class={className}>
      <Icon name="palette" />
      <span>Farbe: {THEMES[theme]}</span>
      <select aria-label="Farbthema" value={theme} onChange={(e) => choose(e.currentTarget.value)}>
        {Object.entries(THEMES).map(([name, label]) => (
          <option key={name} value={name}>{label}</option>
        ))}
      </select>
    </span>
  );
}

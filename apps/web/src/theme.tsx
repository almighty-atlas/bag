import { useState } from "preact/hooks";

import { Icon } from "./icons";

export const THEMES = { blau: "Blau", gruen: "Grün", petrol: "Petrol", koralle: "Koralle" } as const;
export type Theme = keyof typeof THEMES;
const KEY = "bag-theme";

const isTheme = (value: string | null): value is Theme => value !== null && Object.hasOwn(THEMES, value);

/** The color theme of this device; a blocked or missing storage means the default. */
export function storedTheme(): Theme {
  try {
    const value = localStorage.getItem(KEY);
    return isTheme(value) ? value : "blau";
  } catch {
    return "blau";
  }
}

export function applyTheme(theme: Theme): void {
  document.documentElement.dataset["theme"] = theme;
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    // Without storage the choice lasts until the reload.
  }
}

/** One button that steps through the themes, so they can be compared on real content. */
export function ThemeSwitch({ className }: { className: string }) {
  const [theme, setTheme] = useState(storedTheme);
  const next = () => {
    const names = Object.keys(THEMES) as Theme[];
    const chosen = names[(names.indexOf(theme) + 1) % names.length]!;
    applyTheme(chosen);
    setTheme(chosen);
  };
  return (
    <button type="button" class={className} onClick={next} title="Farbthema wechseln">
      <Icon name="palette" />
      <span>Farbe: {THEMES[theme]}</span>
    </button>
  );
}

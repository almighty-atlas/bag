// Generates src/themes.css: Material 3 color roles per theme (light and dark), from one seed
// color each, with Google's material-color-utilities; iOS and Catppuccin use their fixed palettes. Run: node scripts/themes.mjs
import { writeFileSync } from "node:fs";
import { registerHooks } from "node:module";

const THEMES = { blau: "#0061a4", gruen: "#2e6b3f", petrol: "#00707a", koralle: "#a8432a" };
const ROLES = [
  "primary", "onPrimary", "primaryContainer", "onPrimaryContainer", "secondary", "secondaryContainer",
  "onSecondaryContainer", "surface", "onSurface", "onSurfaceVariant", "surfaceContainerLowest",
  "surfaceContainerLow", "surfaceContainer", "surfaceContainerHigh", "surfaceContainerHighest", "outline",
  "outlineVariant", "error", "onError", "errorContainer", "onErrorContainer",
];

// The package ships extensionless ESM imports, which Node only resolves with this hook.
registerHooks({
  resolve(specifier, context, next) {
    try {
      return next(specifier, context);
    } catch {
      return next(`${specifier}.js`, context);
    }
  },
});
const { flavors } = await import("@catppuccin/palette");
const m = await import("@material/material-color-utilities");

const kebab = (name) => name.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`);
const seeded = (seed) => (dark) => {
  const scheme = new m.SchemeFidelity(m.Hct.fromInt(m.argbFromHex(seed)), dark, 0);
  return Object.fromEntries(ROLES.map((role) => [role, m.hexFromArgb(scheme[role])]));
};
// `app` holds the names of styles.css (status tones, selection) that a fixed palette sets itself.
const block = ({ app = {}, ...colors }) => [
  ...ROLES.map((role) => `  --md-${kebab(role)}: ${colors[role]};`),
  ...Object.entries(app).map(([name, value]) => `  --${name}: ${value};`),
].join("\n");

// Android's Material You derives its colors with TonalSpot; #4285f4 is Google's blue.
const android = (dark) =>
  Object.fromEntries(ROLES.map((role) => {
    const scheme = new m.SchemeTonalSpot(m.Hct.fromInt(m.argbFromHex("#4285f4")), dark, 0);
    return [role, m.hexFromArgb(scheme[role])];
  }));

// Apple's system colors and grays, from the specifications in the Human Interface Guidelines
// (values of June 2025). Only the colors: shapes and components stay Material.
const ios = (dark) => {
  const [blue, bg, cell, raised, label, muted, separator, red, tint] = dark
    ? ["#0091ff", "#000000", "#1c1c1e", "#2c2c2e", "#ffffff", "#98989f", "#38383a", "#ff4245", "#0a2f52"]
    : ["#0088ff", "#f2f2f7", "#ffffff", "#e5e5ea", "#000000", "#6c6c70", "#c6c6c8", "#ff383c", "#d9ecff"];
  return ({ primary: blue, onPrimary: "#ffffff", primaryContainer: blue, onPrimaryContainer: "#ffffff",
    secondary: muted, secondaryContainer: tint, onSecondaryContainer: label, surface: bg, onSurface: label,
    onSurfaceVariant: muted, surfaceContainerLowest: dark ? bg : cell, surfaceContainerLow: cell,
    surfaceContainer: dark ? cell : bg, surfaceContainerHigh: raised, surfaceContainerHighest: dark ? raised : bg,
    outline: muted, outlineVariant: separator, error: red, onError: "#ffffff",
    errorContainer: dark ? "#4a1616" : "#ffe3e3", onErrorContainer: label });
};

// Catppuccin (MIT): Latte for light, Mocha for dark, blue as accent.
const mix = (a, b, share) =>
  "#" + [1, 3, 5].map((i) => Math.round(parseInt(a.slice(i, i + 2), 16) * share + parseInt(b.slice(i, i + 2), 16) * (1 - share))
    .toString(16).padStart(2, "0")).join("");
// Roles follow the style guide: Base behind everything, Mantle for panes, Surface for controls,
// Base on accents. Latte controls sit one step lighter, because its text needs the contrast.
const catppuccin = (dark) => {
  const c = Object.fromEntries(Object.entries(flavors[dark ? "mocha" : "latte"].colors).map(([k, v]) => [k, v.hex]));
  const [field, control] = dark ? [c.surface0, c.surface1] : [c.crust, c.surface0];
  const status = (name, color) => ({
    [`${name}-text`]: c.text, [`${name}-bg`]: mix(color, c.base, 0.2), [`${name}-edge`]: color,
  });
  return { primary: c.blue, onPrimary: c.base, primaryContainer: c.blue, onPrimaryContainer: c.base,
    secondary: c.lavender, secondaryContainer: control, onSecondaryContainer: c.text, surface: c.base,
    onSurface: c.text, onSurfaceVariant: dark ? c.subtext0 : c.subtext1, surfaceContainerLowest: c.mantle,
    surfaceContainerLow: dark ? c.mantle : c.crust, surfaceContainer: dark ? c.mantle : c.base,
    surfaceContainerHigh: field, surfaceContainerHighest: field, outline: c.overlay1, outlineVariant: c.surface1,
    error: c.red, onError: c.base, errorContainer: mix(c.red, c.base, 0.2), onErrorContainer: c.text,
    app: { selected: c.blue, "on-selected": c.base, ok: dark ? c.green : mix(c.green, c.text, 0.5),
      ...status("ok", c.green), ...status("warn", c.yellow), ...status("error", c.red) } };
};

const select = (name) => (name === "blau" ? ":root" : `:root[data-theme="${name}"]`);
const schemes = { ...Object.fromEntries(Object.entries(THEMES).map(([name, seed]) => [name, seeded(seed)])), android, ios, catppuccin };
const css = Object.entries(schemes)
  .map(([name, scheme]) => `${select(name)} {\n${block(scheme(false))}\n}\n@media (prefers-color-scheme: dark) {\n${select(name)} {\n${block(scheme(true))}\n}\n}`)
  .join("\n");
writeFileSync(new URL("../src/themes.css", import.meta.url), `/* Generated by scripts/themes.mjs. Do not edit. */\n${css}\n`);

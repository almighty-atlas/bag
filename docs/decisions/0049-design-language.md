# ADR-0049: Material 3 Expressive with own CSS

**Status:** accepted
**Date:** 2027-01-01

## Context

The web UI looked inconsistent. The owner compared three directions, then decided to follow
Google's current design system strictly and to try color themes on top of it.

## Decision

- The UI follows Material 3 Expressive: color roles, type and shape scale, filled text fields,
  filled and tonal buttons with shape morph, filter chips, segmented lists, search bar,
  navigation bar (phones) and rail (from 900 px).
- One deliberate deviation: text fields use the large corner (16 px) and a focus outline
  instead of the 4 px filled field with underline; the owner wants them rounder.
- Keep Preact and hand-written CSS. Google ships no maintained web component set for it:
  Material Web is in maintenance mode without Expressive, Angular Material needs Angular.
- Color roles per theme are generated from one seed color by `scripts/themes.mjs`
  (`material-color-utilities`, Fidelity scheme) into `src/themes.css`. No purple theme.
- Three themes bring their own colors, not their own shapes: Android (Tonal Spot from Google's
  blue), iOS (Apple's system colors) and Catppuccin (Latte and Mocha, blue accent, roles per its
  style guide). Without a choice an iPhone or iPad gets iOS, Android gets Android, anything else
  Catppuccin. Where those palettes miss a 4.5:1 text contrast, the original colors win.
- Font: Google Sans Flex (OFL-1.1). Icons: Material Symbols (Apache-2.0), inlined at build
  time. Both are served by the Bag; nothing is requested from Google at run time.
- Where Material has no spec (timeline heatmap, processing table) the same tokens apply.

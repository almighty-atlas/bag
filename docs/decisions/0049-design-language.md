# ADR-0049: Own design language with tokens, no component framework

**Status:** accepted
**Date:** 2027-01-01

## Context

The web UI looked unstyled-by-default and inconsistent. The owner compared three clickable
directions and chose "cards": soft surfaces, large radii, pill buttons and chips, blue accent,
capture bar and tab bar at the bottom on phones. It borrows from Material 3 but is not it.

## Decision

- Keep Preact and hand-written CSS. No component framework.
- Colors, radii, shadows and the font are CSS custom properties at the top of
  `apps/web/src/styles.css`, with light and dark values.
- One filled primary button per group; other actions are `secondary`, `danger` or `link`.
- Font: Plus Jakarta Sans (OFL-1.1), bundled from `@fontsource-variable/plus-jakarta-sans`
  and served by the Bag itself. No request leaves for fonts or icons.
- Icons: inline SVG in the Lucide style (ISC), replacing emoji. No leather look.

## Rollout

Small pull requests: (1) tokens, font, base components, app icon; (2) phone layout with
bottom tab and capture bar; (3) feed cards and icons; (4) item page and remaining pages.

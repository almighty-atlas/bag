# ADR-0037: Browser extension on the public API, unpacked first

**Status:** accepted
**Date:** 2026-12-15

## Context

Vision C-01 (issue #36) asks for a browser extension that saves page, link, selection and
image in one gesture. The API has no CORS and keeps it that way; extensions may still call
it with host permissions. Two questions were open: how the extension is distributed, and
whether it may link a quote to its page without asking.

## Decision

- **Shape:** Manifest V3 under `apps/extension/`, plain TypeScript compiled by `tsc`,
  without a bundler or runtime dependencies. One `background.js` serves as Chromium service
  worker and Firefox event page (`background.service_worker` and `background.scripts`
  side by side).
- **Access:** a bearer token from the options page, stored in `storage.local`. Requests
  omit cookies. Host access is optional and asked for per origin: the Bag's own origin when
  the options are saved, and an image's origin the first time an image from it is saved.
  `activeTab` and `scripting` only read the selection on the toolbar button or shortcut.
  No content script runs on pages.
- **Selection:** saved as a text item with the note "Zitat aus <title>", plus the page as
  a URL item, and the two are linked (ADR-0030) when the token has `write`. The user saved
  both in one gesture, so the link records that gesture. It is not an automatic grouping of
  unrelated items, which the specification excludes. With a capture-only token nothing is
  linked and nothing fails.
- **Images** are downloaded by the extension, with the user's cookies, and sent as files.
  The server fetches nothing on the user's behalf. Without the site permission, the image
  address is saved as a link instead.
- **Distribution:** unpacked builds for now (`dist/`). Chromium loads them permanently in
  developer mode, Firefox temporarily. A signed build is a later, explicit release step:
  AMO "unlisted" signing for Firefox, optionally the Chrome Web Store. Releases need an
  explicit request (AGENTS.md), and signing needs account keys that do not belong in this
  repository.

## Consequences

- No new runtime dependency; tests use Node's built-in runner, and the only dev
  dependencies are TypeScript and Node's types.
- Firefox users must reload the temporary add-on after each restart until a signed build
  exists. This is tracked in `TODO.md`.
- The token sits in extension storage, readable by anyone with access to the browser
  profile, which is why the options recommend a capture-only token.

## Verification

Unit tests in `apps/extension/src/bag.test.ts`. The Playwright test
`apps/web/e2e/extension.e2e.ts` loads the built extension in Chromium, saves the options and
a quote into the e2e stack, and checks that the link exists. CI runs `web-ext lint`.

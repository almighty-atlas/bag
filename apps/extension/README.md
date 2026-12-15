# Browser extension „In die Tasche“

Saves the current page, a link, the selected text or an image into Bag of Holding with
one click: from the context menu, the toolbar button or **Alt+Shift+B** (the selection,
else the page). Manifest V3 for Chromium-based browsers and Firefox 128+; it speaks only
the public API with a token (vision C-01, ADR-0037).

## Build and install (unpacked)

```sh
cd apps/extension
npm ci && npm test && npm run build    # dist/ is the unpacked extension
```

- **Chromium, Chrome, Edge, Brave:** `chrome://extensions` → developer mode → *Load
  unpacked* → choose `apps/extension/dist`.
- **Firefox:** `about:debugging#/runtime/this-firefox` → *Load Temporary Add-on* → choose
  `dist/manifest.json`. That lasts until Firefox restarts. Firefox installs extensions
  permanently only when they are signed; see ADR-0037.

Then open the extension's options. Enter your Bag's address and a token from the web app's
**Token** page. The extension asks for access to that one address, checks the token and
shows what it may do.

## What gets saved

| Click on | Saved as |
| --- | --- |
| Page | URL item of the page |
| Link | URL item of the link; the link text becomes the note |
| Selection | text item with the note "Zitat aus <page title>", plus the page as URL item; both are linked when the token may write |
| Image | the image as a file, downloaded by the extension with your cookies if you allow that site, else its address as URL item |

Every item has the source `extension`. Each capture carries an `Idempotency-Key` and is
retried up to three times on network errors, 408 and 5xx with that key, so a lost answer
never stores twice. The toolbar badge shows ✓ or ! for five seconds; its tooltip names the
reason for a failure.

## Permissions

`contextMenus`, `storage` (address and token), `activeTab` and `scripting` (to read the
selection of the current tab when you press the button or shortcut). Host access is
optional: only your Bag's origin, asked for on the options page, and an image's site, asked
for the first time you save an image from it. No content scripts run on any page.

**Token.** The token is stored in the extension's local storage. Use a token "Nur
einstecken" (capture only), or "capture + write" if quotes should be linked to their page.
A stolen capture-only token can fill the inbox, but cannot read anything (ADR-0034).

## Tests

`npm test` runs the unit tests with Node's test runner: requests, retries with the same
key, what each click saves, and linking only with the write scope. `apps/web/e2e/extension.e2e.ts`
loads the built extension into Chromium, configures it through its options page and saves
a linked quote into the e2e stack (`scripts/e2e.sh --browser`). CI also runs `web-ext lint`
for Firefox.

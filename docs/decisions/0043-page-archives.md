# ADR-0043: Standalone page archives

**Status:** accepted
**Date:** 2026-12-15

## Context

Vision P-01 (issue #45): links rot. The snapshot `url_fetch` stores (ADR-0015) is the bare
HTML: shown in the sandboxed preview it loses its images, styles and fonts, because the
preview's policy blocks every load (ADR-0006). The Bag should be able to show *what I saw
then*. Loading a page's resources means more requests to more hosts, all of them
SSRF-sensitive, and rendering pages is the most dangerous thing the Bag does. Running
JavaScript on the server (a headless browser) is ruled out: too large an attack surface
and too heavy for a home server.

## Decision

- **What:** for every HTML page `url_fetch` fetches, one extra derived blob `archive`: a
  single UTF-8 HTML file built from the fetched HTML with its images, stylesheets
  (including `@import`, three levels) and fonts inlined as `data:` URIs. The snapshot stays
  exactly the fetched bytes; the archive is a cleaned copy beside it, replaced on rerun.
  No screenshot or PDF: both need a browser engine on the server.
- **Fetching:** every resource goes through the same `UrlFetcher` as the page: DNS first,
  only public addresses, pinned connections, re-checked redirects, size and time limits,
  no cookies, no referrer. Only `<img>` (with `src`, lazy `data-src` or the first `srcset`
  candidate), `<link rel=stylesheet>`, and `url()` / `@import` in CSS are followed;
  scripts, frames, media, icons and preloads are not. Each URL is fetched once.
- **Scope** (`BAG_ARCHIVE_PAGES`): `same-site` (default) fetches only from the page's own
  site (registrable domain, approximated as the last two labels, three under `co.uk`-style
  suffixes), so saving a page tells no third party about it; `all` also fetches from CDNs
  and other public hosts; `off` makes no archive. Limits: `BAG_ARCHIVE_MAX_RESOURCES` (80),
  `BAG_ARCHIVE_MAX_BYTES` (20 MiB of resources) and 60 s per page.
- **Only inert data is inlined:** a resource's type is decided by its bytes, never its
  header: PNG, JPEG, GIF, WebP, AVIF, ICO and SVG images, WOFF/WOFF2/TTF/OTF fonts, and
  `text/css` for stylesheets. Everything else is dropped. SVG is only ever an image (`<img>`
  or CSS), where it cannot run script.
- **Cleaning:** the HTML is re-serialised tag by tag. Dropped with their content: `script`,
  `iframe`, `frame(set)`, `object`, `applet`, `template`, `noembed`, `video`, `audio`,
  `canvas`, `portal`, `fencedframe`, `dialog` and SVG animation elements; dropped as tags:
  `embed`, `base`, `source`, `track`, `param`, `slot`, `link` (stylesheets become
  `<style>`), `meta` with `charset` or `http-equiv`. Attributes: every `on*`, `srcdoc`,
  `srcset`, `action`, `formaction`, `ping`, `integrity` and similar are removed; links
  keep only `http(s)`, `mailto` and `tel` targets, made absolute, opening in a new tab;
  other URL attributes keep only `#fragments`. Malformed tag and attribute names are
  dropped. CSS cannot close its `<style>` element (`</` is escaped), and unfetched
  `url()`s become `about:invalid`.
- **Policy inside:** the archive's head starts with `<meta charset="utf-8">` and a
  Content-Security-Policy `default-src 'none'; style-src 'unsafe-inline'; img-src data:;
  font-src data:; form-action 'none'; base-uri 'none'`, so even opened directly from disk
  it loads nothing and runs nothing.
- **Serving:** `GET /api/v1/items/{id}/archive` like the snapshot: an attachment,
  `application/octet-stream`, `nosniff`, `CSP: sandbox`. The web UI shows it only in the
  `sandbox=""` iframe with the preview policy (now also allowing `data:` fonts). The item
  detail carries `archive` (size, counts, scope).

## Consequences

- Archives cost storage: up to about 27 MB per page at the limits, usually far less.
  Existing links get one with `bag reprocess --kind url --scope all`, which also refetches
  the page.
- Pages that build their content with JavaScript archive as empty as their snapshot; the
  browser extension (C-01) sending the rendered DOM is the later answer.
- `same-site` misses images on CDNs; the owner can switch to `all`, accepting that those
  hosts see the request.
- The sanitiser is an allowlist of behaviour, not a full HTML parser; the sandbox and CSP
  remain the real barrier, the cleaning is the second one.

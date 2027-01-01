# TODO — prioritized delivery plan

Only actionable outstanding work. Product direction:
[concept v0.2](docs/concepts/product-concept-v0.2.md).
Implementation contract: [spec §17–18](docs/spec.md#17-mvp-scope-and-release-gates).
Actual behavior: [architecture](docs/architecture.md).
The [Shared Shelf concept](docs/concepts/shared-shelf.md) and
[ADR-0020](docs/decisions/0020-shared-shelf.md) still apply:
Shelf is a view over persisted Bag items, not a second transport/store.

## Current baseline and rules

- Phases 0–2 (durable API capture, PostgreSQL job processing, initial search,
  soft delete, export/import) and a web/PWA shell are implemented.
- Independent source review on 2026-10-31 identified the gaps below.
  Browser-specific outcomes must be reproduced on real devices before claiming
  a fix. No application fix is performed by this documentation update.
- Work in order: Phase 3A (correctness) → 3B (safe cards/UX) →
  3C (neutral relations) → 3D (local metadata). Linux DMS feasibility can
  begin after the Phase 3A API contract is reliable; Phase 5 closes the
  complete cross-device experience. Android/macOS tests begin in **3A**.
- **Device scope for now (2026-11-21):** real-device checks run on the CachyOS
  desktop, a MacBook (Safari) and an iPhone (Safari and the installed PWA).
  Android, Windows, other browsers and screen readers other than VoiceOver are
  deferred: their checks are collected under
  [Deferred platform checks](#deferred-platform-checks) and do not block 3A/3B
  for now.

## For the owner later — things only you can do

A collected checklist of what agents cannot do (real devices, the production host, outside
accounts, decisions). Each line points to the full entry below; tick it here and there.

- [x] **Push and merge** vision waves 1–4 (PR #54, merged 2026-12-15).
- [x] **Push and merge** wave 5 (PR #69, merged 2026-12-15).
- [x] **Production host (tiny02, homelab repo `stacks/tiny02/bag`):** waves 1–5 deployed
      with the homelab's `scripts/deploy-bag.sh` (tag `20261215-37e67cc`, 2026-12-15);
      `bag fsck` (one unreferenced object, left to the nightly `bag gc`) and
      `bag reprocess --scope all` ran. A forgotten test stack `bag-test` on tiny01 with
      the same Traefik host rule took over `bag.zeusu.de` after the redeploy (502) and was
      removed.
- [ ] **Restore drill for the homelab backups:** backups on tiny02 are the homelab's own
      (`pg-dump.sh` 02:50 plus Backrest of `~/docker/bag/storage`), not
      `scripts/backup.sh`; a drill for that format is still open
      ([wave 1](#vision-wave-1--trust-built-2026-12-15)).
- [ ] **OCR on the server:** the image on tiny02 has Tesseract since 2026-12-15; watch
      worker memory and time on real scans and phone photos
      (`ssh tiny02 'docker stats --no-stream bag-worker'`; limit 1500M).
- [x] **Dependabot (2026-12-15):** #56 and #58–#68 taken over together with the fixes they
      needed (Preact 11 types, mypy 2, the WebKit outbox test); #55 (PostgreSQL 19) and the
      Python 3.15 half of #57 declined and ignored in `.github/dependabot.yml`.
- [ ] **Planned upgrades:** PostgreSQL 17 → 18/19 (dump and restore, new data directory in
      the image; dev compose and tiny02 together) and Python 3.12 → 3.13+ (pyproject, CI and
      the image together, once pydantic-core ships wheels).
- [ ] **Pillow advisory:** drop the `--ignore-vuln CVE-2026-137940` exception and its
      `ImageMath` guard in `.github/workflows/ci.yml` once a fixed Pillow release is out.
- [ ] **Old branches:** 19 branches of merged PRs (#1–#27) are still on GitHub; delete them
      from your machine (agents here may not delete refs) and turn on Settings → "Automatically
      delete head branches". All their PRs are merged; three (`docs/product-concept-v0-2`,
      `docs/shared-shelf-concept-20261028`, `fix/bag-v02-mockup-assets`) were squash-merged,
      so their commits show as "ahead" but their content is in main.
- [ ] **iPhone:** build the iOS Shortcut from the guide and share its iCloud link (C-08);
      try chips, facets, saved searches, the timeline heatmap and the PDF page view in the
      PWA ([wave 2](#vision-wave-2--reach-built-2026-12-15-except-c-02),
      [wave 3](#vision-wave-3--find-everything-again-built-2026-12-15)).
- [ ] **Browser extension:** sign an unlisted build on AMO with your API key and use it
      daily (C-01).
- [ ] **Mail to the Bag (C-05):** set up the mail folder and its filter rule, then add
      `BAG_MAIL_*` (host, user, allowed senders; the password as a Dockhand stack env) to
      `stacks/tiny02/bag/compose.yaml` in the homelab repo and redeploy
      ([wave 4](#vision-wave-4--keep-what-matters-built-2026-12-15)). Archives and link
      checks for existing links already ran (`reprocess --scope all`, 2026-12-15).
- [ ] **Imports (C-09):** try `bag import --from … --dry-run` with real exports from
      Pocket, Keep, bookmarks or notes before the real import
      (`ssh tiny02 'docker exec -i bag-api bag import --from …'`, the export file copied in).
- [ ] **Try wave 5 on the devices:** a Wiedervorlage, `[[` mentions in a note, and
      `bagc mcp` with a "Nur lesen" token in Claude Desktop or Claude Code
      ([wave 5](#vision-wave-5--help-me-think-built-2026-12-15-except-a-01a-03)).
- [ ] **Homelab notes:** write down the `bag-test` incident (a forgotten test stack with
      the same Traefik host rule took over `bag.zeusu.de`), e.g. as a lessons-learned in
      the homelab repo.
- [ ] **Linux Shared Shelf (C-02, #39):** install the prototype `clients/dms-shelf` on the
      Niri/DMS machine and run its 17-step test plan (Phase 4).
- [ ] **Decide:** Background Sync for the outbox once Android is in scope (V-03); inline
      PDF rendering on a page (F-06, ADR-0005); how to run models for A-01/A-03 (deferred by
      the owner on 2026-12-15, see below). Vision §15 is otherwise answered (Open Source).
- [ ] **Real-device checks** still listed in Phases 3A–5 below (smoke test, fast actions,
      mobile UX, Merkliste, links, link cards) and the deferred Android checks.

## Design rollout (ADR-0049)

- [x] Material 3 Expressive: themes, font, icons, components, navigation bar and rail.
- [ ] Owner picks the default color theme.
- [ ] Owner judges the result on the iPhone.

## Vision wave 1 — trust (built 2026-12-15)

The [vision](docs/concepts/vision-herzensprojekt.md) §13 order is tracked as GitHub issues
#29–#53 (labels `vision`, `welle-1` … `welle-5`). Wave 1 is built and tested: S-06 supply
chain, Q-01 export round trip at scale, V-01 `bag fsck` (ADR-0032), V-08 kill-and-restart
e2e test, V-02 backup and restore drill (ADR-0033). Still open, on the real server:

- [ ] **Schedule backup and drill on the production host:** `scripts/backup.sh` nightly and
      `scripts/restore-drill.sh "$(cat <root>/LATEST)"` monthly (cron or systemd timer, run
      from the repository checkout), plus an off-site copy of the backup root with the
      backup tool of choice (restic/borg). Only the owner can do this (no SSH from agents).
- [ ] **First full integrity check on the real Bag:** run `bag fsck` once with the default
      `--sample 1`, then watch `fsck_completed`/`fsck_finding` in the worker log after the
      nightly maintenance runs (`BAG_FSCK_SAMPLE=0.1`).
- [ ] **Dependabot follow-up:** review the first grouped version-update PRs; major updates
      are pending for `actions/checkout` (v7), `actions/setup-node` (v7),
      `actions/upload-artifact` (v7) and `astral-sh/setup-uv` (v10). Watch for the npm
      tree-update failure seen in PR #27.

## Vision wave 2 — reach (built 2026-12-15, except C-02)

Built and tested: S-02 token scopes (ADR-0034), C-08 iOS Shortcut guide, V-03 offline
outbox (ADR-0035), C-03 `bagc` (ADR-0036), C-01 browser extension (ADR-0037). C-02, the
Linux Shared Shelf (#39), needs approval and real Niri/DMS hardware. Still open:


- [ ] **iOS Shortcut on a real iPhone (C-08, #35):** build "In die Tasche" from
      `clients/ios-shortcut/README.md`, run the four first tests, correct action names
      that differ, then export a shareable iCloud link and import questions for server and
      token, and link it from the guide. The Android quick-settings tile from C-08 needs a
      TWA, which does not exist yet.
- [ ] **Signed browser extension (C-01, ADR-0037):** Firefox keeps an unpacked extension
      only until restart. Sign an unlisted build on AMO (needs the owner's AMO API key,
      outside this repository), optionally publish to the Chrome Web Store, and try the
      extension daily on the owner's browsers, including the image permission prompt.
- [ ] **Outbox without an open tab (V-03, ADR-0035):** waiting form captures are sent
      only while the app is open. Background Sync would close the gap in Chromium; Safari
      has no equivalent. Decide once the PWA is used on Android.

## Vision wave 3 — find everything again (built 2026-12-15)

- [x] **Search language, facets, saved searches** (F-01/F-08/F-02, #42,
      [ADR-0038](docs/decisions/0038-search-language.md), migration `0012_saved_searches`):
      `art:`, `tag:`, `sammlung:`, `site:`, `jahr:`/`vor:`/`nach:` in the browser's time
      zone, `ist:gemerkt`, `hat:notiz|tag|sammlung|link`, `-` to exclude; chips in the web
      UI, facets by kind, year, tag and site, saved searches in the export.
- [x] **PDF hits name their page** (F-06, #41, [ADR-0039](docs/decisions/0039-pdf-pages.md)):
      page offsets from `pdf_text`, `page` and a page snippet in search results, page text
      view in the web UI.
- [x] **Timeline and "Heute vor einem Jahr"** (F-03, #43): day counts per year and per
      year overall, heatmap with month list in the web UI, days and months open as
      `am:` searches, earlier years' items of today's date.
- [x] **OCR for images and scanned PDF pages** (P-04, #40,
      [ADR-0040](docs/decisions/0040-ocr.md)): Tesseract `deu+eng` in a limited child
      process, processor `ocr` for images, scanned pages in `pdf_text` (30 pages, 180 s per
      run), `recognised` on the item detail and a hint in the web UI.
- [ ] **OCR, still open:** run `bag reprocess` on the real Bag; try receipts and letters
      photographed with the iPhone; decide whether PDFs with more than 30 scanned pages
      need higher limits; handwriting is out of scope.
- [ ] **Timeline, still open:** try the heatmap on a phone (cells are 18 px on touch screens;
      the month list is the larger target).
- [ ] **PDF pages, still open:** existing PDFs need `bag reprocess` for page numbers;
      rendering the PDF itself on that page would need inline PDFs (ADR-0005).
- [ ] **Search language, still open:** try the chips, facets and saved searches on a
      phone; decide whether facet counts need SQL aggregation beyond 5,000 hits.
- [ ] **Known search misses** from the golden queries (F-09, `tests/search_quality`):
      compound parts inside body text ("Hotelbuchung" for `hotel`), `tuev` for "TÜV",
      typo tolerance. Each fix shows up as a better baseline.

## Vision wave 4 — keep what matters (built 2026-12-15)

- [x] **Link watcher** (P-02, #46, [ADR-0041](docs/decisions/0041-link-watcher.md)):
      due links are fetched again in the daily maintenance (30 days, 40 per run, one per
      host), marked gone, unreachable or changed in `metadata.link_check`, badges in the
      feed, a notice with "Archivierte Fassung anzeigen", `ist:offline` / `ist:verändert`,
      `bag check-links`.
- [x] **Standalone page archives** (P-01, #45, [ADR-0043](docs/decisions/0043-page-archives.md)):
      `archive` blob beside the snapshot with images, styles and fonts inlined through the
      SSRF-guarded fetcher, active content removed, CSP inside; "Archiv ansehen" in the
      sandboxed preview; scope `same-site` by default.
- [ ] **Page archives, still open:** decide `BAG_ARCHIVE_PAGES` (`same-site` vs `all`);
      run `bag reprocess --kind url --scope all` on the real Bag and watch storage; a
      screenshot or PDF of the page would need a browser engine (later, if ever); pages
      built by JavaScript need the extension to send the rendered DOM.
- [x] **Imports from other apps** (C-09, #47, [ADR-0042](docs/decisions/0042-legacy-imports.md)):
      `bag import --from` bookmarks, Pocket, Raindrop, Instapaper, Keep, Evernote,
      Markdown/Obsidian/Apple Notes folders and Telegram; original dates, tags, folders,
      linked attachments, idempotent reruns, `--dry-run`.
- [ ] **Imports, still open:** try them with your real exports (formats change; send a
      sample of anything that is refused); decide whether a web upload for imports is
      wanted.
- [x] **Mail to the Bag** (C-05, #48, [ADR-0044](docs/decisions/0044-mail-to-the-bag.md)):
      IMAP folder over TLS read by the worker every 5 minutes (`bag mail-fetch` by hand),
      sender allowlist, `.eml` original, attachments as linked items, `mail_text`
      processor, sandboxed HTML view, `art:mail`.
- [ ] **Mail, still open:** create the mailbox or folder and its forwarding or filter
      rule, set `BAG_MAIL_*` with an app password, run `bag mail-fetch` once and forward
      a real invoice and booking; tested here only against a fake IMAP server.
- [ ] **Link watcher, still open:** watch the first runs on the real Bag (log event
      `links_checked`); tune the batch and the change threshold if dynamic pages show as
      changed too often.

## Vision wave 5 — help me think (built 2026-12-15 except A-01/A-03)

- [x] **Wiedervorlage** (O-04, #49, [ADR-0045](docs/decisions/0045-reminders.md)):
      `item.remind_at`, set and clear per item, `GET /api/v1/reminders?due=`, "Fällig" card on
      top of the feed, reminder card in the item view, `ist:fällig` / `ist:wiedervorlage`.
- [x] **Mentions** (O-01, #50, [ADR-0046](docs/decisions/0046-mentions.md)): `[[` in the
      capture field and the note field suggests items and inserts `[[id|label]]`; a
      directed `mentions` relation per mention, "Erwähnt in" in the item view, links in text.
- [ ] **Mentions, still open:** resolve name-based wiki links from Obsidian/Markdown imports
      (`[[Notiz]]`); try typing `[[` on the iPhone keyboard.
- [x] **MCP server** (A-04, #51, [ADR-0047](docs/decisions/0047-mcp-server.md)): `bagc mcp`,
      stdio, read-only tools `search_bag`, `get_item`, `list_links`, `recent_items`;
      `save_to_bag` only with `--allow-capture` and the capture scope.
- [ ] **MCP, still open:** connect Claude Desktop or Claude Code with a read-only token and
      try real questions; audit log (V-05) and a remote endpoint need their own ADRs.
- [ ] **Wiedervorlage, still open:** Web Push only with its own ADR (vendor push services);
      try setting and finishing reminders on the iPhone.

## Phase 3A — Capture reliability and usable retrieval (first)

- [ ] **Android POST Share Target** (deferred, see
      [Deferred platform checks](#deferred-platform-checks)): reproduce shared URL + title + text,
      plain text, image and file on a real Android browser/PWA. URL
      classification with extra title/text is fixed and covered by a vitest
      test that runs the real `sw.js` on a multipart POST in Node, and by browser tests
      (`apps/web/e2e/share.e2e.ts`) that post the share form to the real service worker in
      Firefox, Chromium and WebKit; still open: a real-device test.
- [x] **Prefix and substring search** ([ADR-0025](docs/decisions/0025-prefix-and-substring-search.md),
      migration `0006_search_partial`): `urlaub` finds the tag `Urlaubstest`, `31` and `109`
      find `IMG_3109.webp`; prefixes in title, filename, tags, note and URL, substrings of
      three or more characters in filenames, whole words before partial hits, measured on
      30,000 items.
- [x] **Search follow-ups** ([ADR-0026](docs/decisions/0026-search-follow-ups.md),
      migration `0007_search_followups`): URL host/path words, accent folding in titles,
      names, tags, notes, URLs and the query, name substrings in titles and tags
      (`regal` finds `Bücherregal`, `müller` finds `mueller.pdf`), name hits in the snippet,
      "Teiltreffer" label in the feed, rank cap for common words (283 → 94 ms at 12,000
      matches), tag rename/delete measured (5,000 items of 10 KB ≈ 15 s, within the 120 s
      re-index timeout) and cheaper to rebuild.
- [ ] **Search, still open:**
      - Check the "Gefunden in"/"Teiltreffer in" line, name snippets and filename/tag
        retrieval (`urlaub`, `31`, `regal`) on real devices; only API integration tests
        and vitest cover them.
      - Run `scripts/search_bench.py`-style timings (read-only queries) and a tag rename on
        the real Bag once it is large; move tag re-indexing to a background job only if a
        tag approaches about 40,000 large items (ADR-0026).
      - Extracted text is accent-folded since ADR-0029 (`cafe` finds a saved "Café"), but
        not substring-searched or transliterated (`mueller` misses `Müller` in a PDF); decide
        only with a measured need and cost. Check `cafe` again on CachyOS (device test l12).
- [ ] **Immediate real-device smoke test** (CachyOS, macOS, iPhone; Android
      parts deferred): macOS browser paste/save→Bag, iPhone upload/paste→Bag;
      refresh and retrieve from a second device. Check that
      saved text shows its excerpt in the feed (API and line selection are
      tested; the rendered card and its two-line clamp are not). Cover
      interrupted upload, auth expiry, server restart and accurate success,
      including that retrying an unanswered text/URL/file save (stable client
      retry ID, built and unit-tested) creates no duplicate. A lost answer followed by an
      unchanged second save, and a save after the session ended elsewhere, are covered by
      the browser tests in Firefox, Chromium and WebKit; server restart is not.
      Also: two shares in a row, one saved and one discarded, and an app update
      with unsaved shares (pending share batches are built and unit-tested
      in Node; no component or device test yet).

**3A done when:** no silent share loss, wrongly categorized URL, false
save acknowledgement or unintended same-action retry duplicate; text and
filename retrieval work on actual clients (the API side of filename and tag
retrieval is done and tested; the client check is the open item above). For
now "actual clients" means CachyOS, macOS and iPhone; Android follows later.

## Phase 3B — Secure previews and daily-use UI

- [x] **Thumbnail ADR** ([ADR-0023](docs/decisions/0023-safe-image-thumbnails.md)):
      Pillow in an isolated child process, `thumbnail` blob role, restricted
      inline response. Original and snapshot downloads stay attachments.
- [x] **Image preview pipeline, backend:** `thumbnail` processor, authenticated
      owner-scoped `GET /api/v1/items/{id}/thumbnail`, corruption, bomb and
      tamper tests.
- [x] **Image preview UI:** responsive image cards in feed and search and a
      larger preview in the detail view, using only the thumbnail endpoint, with
      readable fallbacks for loading, `404`, damaged, skipped, failed and
      still-processing thumbnails; `thumbnail_available` on summaries and
      details (ADR-0023). Component tests and one headless Chromium pass.
- [ ] **Image preview follow-ups:**
      - Check the cards and detail on real macOS and Android browsers (only
        headless Chromium on Linux at 1280 and 390 px was used).
      - Check the feed's self-refresh (queued → ready, new thumbnails, tab
        hidden/visible) on real macOS and Android browsers. A new thumbnail
        appearing without a reload is covered by the browser tests (Firefox,
        Chromium, WebKit); tab hidden/visible only by vitest with fake timers.
- [ ] **Thumbnail follow-ups:** measure worker memory on the production host
      against ADR-0023's 1 GiB child limit; decide on HEIC/AVIF and color
      profile handling if real captures need them.
- [x] **Fast actions** ([ADR-0027](docs/decisions/0027-fast-actions.md)): paste of
      images and files (field or page) uploads at once, pasted text fills the form,
      "Einfügen" button; "⋯" menu per feed row and detail actions to open, download,
      copy and share; German labels for kinds, states and processors.
- [ ] **Fast actions on real devices:** paste on Android/iOS (long press), Safari and
      Firefox clipboard permission prompts, sharing files from the installed PWA, copy
      of a long text in Safari (pending ClipboardItem), screen reader pass of the menu.
- [x] **Mobile-first layout, navigation and status messages**
      ([ADR-0024](docs/decisions/0024-mobile-first-web-ui.md)): menu button on
      phones, "Tags & Sammlungen", capture and search first, labelled collapsible
      filters, no horizontal overflow from 320 to 1280 px (headless Chromium without mobile emulation, mocked API),
      success/warning/error tones, compact image cards.
- [ ] **Mobile UX on real devices:** repeat the iPhone PWA and CachyOS desktop
      passes after ADR-0024: menu, file picker, date fields, status tones, image
      cards, safe areas. Also open: no keyboard test in a real Safari and no screen-reader
      pass. The browser tests (`scripts/e2e.sh --browser`: Firefox, Chromium, WebKit as
      iPhone, incl. sideways overflow 320–1280 px) run in CI.
- [ ] **Shelf follow-ups:** tags/collections remain in filters or secondary
      organization; keep the browser upload fallback where native share
      integration is absent.
- [x] **Merkliste** ([ADR-0028](docs/decisions/0028-merkliste-pinned-at.md), migration
      `0008_pinned`): `item.pinned_at`, `PUT`/`DELETE /items/{id}/pin`, `GET /pins`,
      `pinned` filter, export/import; "Merken" in menu and item view, Merkliste page
      with undo.
- [ ] **Merkliste on real devices:** pin on one device, see it on the second after a
      reload (macOS, Android, iPhone PWA); screen reader pass of the toggle and undo.
      Two signed-in browsers (pin in one, reload the other) are covered by the browser
      tests.

**3B done when:** users can recognize, open and reuse saved text, images,
links and files on both macOS and Android; unsafe originals are never
served inline for cosmetic previews.

## Phase 3C — Neutral, accessible item links

- [x] **Relation ADR + migration** ([ADR-0030](docs/decisions/0030-neutral-item-links.md),
      migration `0010_neutral_links`): no self-links, one related_to row per unordered pair
      (smaller id first), imported rows normalized, owner-scoped foreign keys kept; unlink
      deletes the row and undo links again; trash hides links, restore brings them back,
      purge removes them. duplicate_of stays separate.
- [x] **Relation API:** `GET /items/{id}/links`, `PUT`/`DELETE /items/{id}/links/{other}`,
      owner-scoped, idempotent from either side, one row under concurrent requests; `422`
      for self-links, `404` for unknown, foreign or trashed items.
- [x] **Link panel:** "Verknüpft" in the item view with open, "Lösen" and undo;
      "Verknüpfen…" searches and links several items at once, keyboard and touch, no
      dragging. Vitest and browser tests (Firefox, Chromium, WebKit as iPhone).
- [x] **Regression tests:** A↔B once in either direction; A↔A denied; no cross-owner or
      trashed-item links; restore preserves links; unlink never changes either item;
      migration and import normalization.
- [ ] **Links on real devices:** link and unlink on the iPhone PWA and in Safari on macOS;
      VoiceOver pass of the panel (checkbox labels, "Lösen" names, undo notice).

**3C done when:** two existing items can be linked and unlinked safely,
independently of AI, semantic types, galleries or dragging gestures.

## Phase 3D — Useful local link cards and provenance

- [x] **Page hints** ([ADR-0031](docs/decisions/0031-link-metadata-and-field-provenance.md)):
      Open Graph, Twitter, canonical, meta and JSON-LD from the already fetched page, bounded
      plain text, no image URLs, no extra request; broken hints only mean fewer fields.
- [x] **Field provenance and user overrides:** `metadata.fields` records user (set or
      cleared) or `url_fetch` with its hint; defaults never fill a field the user owns, so
      reprocessing keeps a cleared or changed title. Confidence stays empty for parsed hints.
- [x] **Link cards:** description and site in the feed, "Seite" card and title source in the
      item view, "Seitentext" as the match reason for page text.
- [ ] **Link cards, still open:** check real pages from the CachyOS desktop and iPhone (only
      a local test server and unit fixtures were used); reprocess existing links on the real
      Bag (`bag reprocess --kind url --scope all`); decide whether the description should be searchable (needs a search-vector
      migration) and whether a "use the page title again" action is wanted.

**3D done when:** common saved links have helpful previews without
mandatory cloud providers or unwanted overwrite of user input.

## Phase 4 — Linux Shared Shelf: validate, then build minimal slice

Approved by the owner on 2026-12-15 (vision C-02, #39). Prototype built: the DMS widget
`clients/dms-shelf/BagShelf` over `bagc` ([ADR-0048](docs/decisions/0048-dms-shelf.md)); the
owner runs the test plan in `clients/dms-shelf/README.md` and the results go here.

- [ ] On Niri+DMS 2.0 validate popout, native drop/paste payloads,
      recent API items and supported OS open/copy/download. If DMS is
      unsuitable, record the result and use GTK4/libadwaita fallback.
- [ ] First functional API-only Shelf: stable retry ID, secure
      Secret Service credentials, uploading/saved/failed feedback,
      same durable item view and no new sync/store.
- [ ] Verify real Linux→macOS retrieval before optional Wayland
      drag-out. Only add a local retry queue if tests prove the need.

## Phase 5 — Mobile Shelf finish and three-device acceptance

- [ ] Retest Android system share and compact PWA after 3A/3B fixes.
      Keep iOS/unsupported phone browser-upload fallback.
- [ ] End-to-end Linux ↔ macOS ↔ Android: URL, text, file, search,
      original retrieval; token error, size/timeout/offline feedback,
      repeated shares and successful refresh on second device.

## Deferred platform checks

Not in the current device scope (see the rules above); pick up when an Android
phone or another platform is at hand. Nothing here is verified yet.

- [ ] **Android Share Target:** shared URL + title + text, plain text, image and
      file from a real Android browser/PWA; two shares in a row (one saved, one
      discarded); an app update with unsaved shares. The real service worker is
      covered in desktop browsers, not the Android share sheet itself.
- [ ] **Android UI:** image cards, detail preview and feed self-refresh (tab
      hidden/visible) in Chrome; paste by long press; sharing files from the
      installed PWA; Merkliste after a reload.
- [ ] **Other browsers and assistive tech:** a second Linux browser, Windows,
      TalkBack and Orca passes of the menu, Merken toggle and undo.
- [ ] **Phase 5 Android legs:** Android system share in the end-to-end
      Linux ↔ macOS ↔ Android run.

## Later — separate approvals, not current feature work

- [ ] **Entity/origin ADR:** compare derived/external Items with an
      origin field + identifiers against a distinct entity table.
      Define ownership, export, orphan handling and feed behavior;
      preserve each capture. No expensive automatic feed grouping yet.
- [ ] **Book/video intelligence:** optional ISBN/Open Library opt-in;
      safe click-to-load video player with CSP/provenance ADR.
      No mandatory Amazon scraping or Google Books for the core.
- [ ] **Drag/drop and galleries:** only after the accessible relation
      dialog, with explicit gallery action and evaluated ordered
      collections. Do not duplicate image originals.
- [ ] **DAV-0:** parse user-provided .ics/.vcf as ordinary file Items.
      Full read-only CalDAV/CardDAV sync needs a separate approved ADR
      for secrets, identity, discovery, recurrence, access and retention;
      bidirectional writes come later.
- [ ] **Text edits ADR:** determine if text remains immutable with
      notes or becomes explicitly versioned.
- [ ] **AI/semantic retrieval (historical Phase 6):** approved by the owner on 2026-12-15
      as vision wave 5 (A-01 local semantic search, A-03 answers with sources), then
      **deferred** the same day until the owner has chosen where models run. Known
      options: the homelab's Ollama on tiny01 already serves `bge-m3` embeddings (for
      Paperless, via a restricted Traefik route), and Bonsai 2 runs on the owner's desktop
      when it is on. Do not build it before the owner picks one.

## Excluded from the capture-first MVP

No LocalSend/P2P, universal clipboard sync, native macOS/Android
applications as prerequisites, temporary Shelf datastore, automatic
expiry, rich-text editor, graph UI, automatic playlist/price engine,
complex multi-capture grouping, full calendar/contact editor,
automatic merge of original Items, or obligatory AI/cloud services.

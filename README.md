# Bag of Holding

> A self-hosted, capture-first personal memory system. Drop anything in. Organize later. Retrieve by meaning.

**Status:** Capture, processing, search, organization, export and the Preact web/PWA
interface are implemented. A web Share Target exists for Android; device-level
end-to-end testing and mobile UX polish remain. The Linux desktop integration is
not yet implemented.

## What it is

Bag of Holding lets you put files, images, documents, URLs, text and code into one place without choosing folders, tags or types first. Originals are always preserved. Enrichment such as text extraction and search indexing runs afterwards, and AI features are optional and replaceable. The server is the memory; the Linux drop target, web UI and mobile sharing are thin clients of one API.

## Shared Shelf

Bag's **Shelf** is a compact cross-device view of the same durably saved items.
On Linux a DMS 2.0 integration is the first prototype target; on macOS the existing
web app is the first client; on Android the PWA is opened from the home screen or
the system Share menu. There is no separate temporary shelf, device-to-device
transfer system, LocalSend integration or automatic clipboard synchronization.
See [the agreed concept](docs/concepts/shared-shelf.md) for workflows and scope.

## Documents

| File | Purpose |
|---|---|
| [`docs/spec.md`](docs/spec.md) | Product vision, architecture, domain model, API, security, roadmap |
| [`docs/concepts/product-concept-v0.2.md`](docs/concepts/product-concept-v0.2.md) | Consolidated product and UX concept (review v0.2), six desktop/mobile mockups, prioritized roadmap |
| [`docs/concepts/shared-shelf.md`](docs/concepts/shared-shelf.md) | Agreed cross-device Shelf concept for Linux, macOS and Android; boundaries and rollout |
| [`AGENTS.md`](AGENTS.md) | Working rules, priorities, conventions and definition of done for coding agents |
| [`TODO.md`](TODO.md) | Actionable outstanding work, starting with Phase 0 |
| [`docs/architecture.md`](docs/architecture.md) | The architecture as built |
| [`docs/data-model.md`](docs/data-model.md) | Schema and migration rules |
| [`docs/capture-pipeline.md`](docs/capture-pipeline.md) | Capture, durability and errors |
| `docs/decisions/` | Architecture decision records |

## Quickstart

Requirements: Docker with Compose. Run from the repository root:

```sh
cp .env.example .env
docker compose --env-file .env -f deploy/compose/compose.yaml up -d postgres
docker compose --env-file .env -f deploy/compose/compose.yaml build
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api bag migrate
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api bag init
docker compose --env-file .env -f deploy/compose/compose.yaml up -d bag-api bag-worker
curl --fail http://localhost:8000/ready
```

Save the printed token in your password manager. It is shown once; only its SHA-256
hash is stored. Re-running initialization leaves users and tokens unchanged.
Migrations always run explicitly, never on container startup.

Capture and read text (requires curl and Python 3). Enter the token after `read`;
input is hidden:

```sh
read -r -s BAG_TOKEN
export BAG_TOKEN
CAPTURE_ID=$(python3 -c 'import uuid; print(uuid.uuid4())')
CAPTURE_RESPONSE=$(curl --fail-with-body -sS http://localhost:8000/api/v1/capture/text \
  -H "Authorization: Bearer $BAG_TOKEN" \
  -H "Idempotency-Key: $CAPTURE_ID" \
  -H 'Content-Type: application/json' \
  --data '{"content":"Grüße aus dem Bag 💼","user_note":"Meine erste Notiz"}')
printf '%s\n' "$CAPTURE_RESPONSE"
ITEM_ID=$(printf '%s' "$CAPTURE_RESPONSE" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
curl --fail-with-body -sS "http://localhost:8000/api/v1/items/$ITEM_ID" \
  -H "Authorization: Bearer $BAG_TOKEN"
unset BAG_TOKEN
```

Retries must reuse the same key. Alternatively send `client_capture_id` in JSON;
if both keys are supplied they must match. Reusing a key returns the original item
even if the payload changes. Equal text with a new key creates another item and
reports `duplicate_of`. Text is returned as JSON and must be escaped when displayed.

The capture response reports `processing_status: queued`. Within about a second the
worker runs the processors; `GET /api/v1/items/{id}` then shows `processing_status:
ready` and `extracted_text`. Per-processor state is available at
`GET /api/v1/items/{id}/processing`, see below.

API docs: <http://localhost:8000/docs>; OpenAPI: <http://localhost:8000/openapi.json>.
`/health` checks liveness; `/ready` checks PostgreSQL and the expected schema revision.
Both API and worker expose these endpoints.

## Processing and enrichment

Update existing installations. This version adds a migration for the job queue,
another (`0005_search_fields`) that re-indexes every item for filename and tag search
a third (`0006_search_partial`, creates the `pg_trgm` extension, backfills a second
small search vector and builds two indexes) for prefix and substring search and a fourth
(`0007_search_followups`, creates the `unaccent` extension and rebuilds every search vector)
for accent folding, URL words and substrings in titles and tags, plus `0008_pinned` (adds
the Merkliste column, no rewrite) and `0009_fold_text` (rebuilds every search vector for
accent folding of the extracted text) and `0010_neutral_links` (link constraints; it
deletes imported self-links and reverse-order duplicate links, never an item) and
`0011_token_scopes` (token scopes and expiry; old tokens keep full access), each in one
transaction (`0006`, `0007` and `0009` also need `VACUUM ANALYZE item` afterwards), so back up first, stop or idle the API and worker, and run
`bag migrate` before starting the new containers; until then `/ready` reports
`not_ready` on purpose. Tokens and data are preserved:

```sh
docker compose --env-file .env -f deploy/compose/compose.yaml build
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api bag migrate
docker compose --env-file .env -f deploy/compose/compose.yaml exec -T postgres \
  sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "VACUUM ANALYZE item"'
docker compose --env-file .env -f deploy/compose/compose.yaml up -d bag-api bag-worker
```

Every capture schedules the processors in the same transaction as the item:
`mime_detect` verifies the type from stored bytes, `text_extract` fills
`extracted_text` for text captures and UTF-8 text files (up to 1 MiB),
`language` sets `de` or `en` when the text clearly reads as German or English
(which selects the stemmer for search), `url_fetch` archives saved links,
`image_meta` records image dimensions from the file header and `pdf_text` makes
the text layer of PDFs searchable; scanned pages without a text layer are recognised
by local OCR (Tesseract, German and English, ADR-0040), and so are words in PNG, JPEG,
WebP and GIF images (processor `ocr`). Without `tesseract` installed these steps are
skipped. `thumbnail` re-encodes PNG, JPEG, WebP and GIF images into a small WebP
without metadata, served only by `GET /api/v1/items/{id}/thumbnail` (needs the
same token or session as every other route; originals still download as
attachments). Other binaries are stored unchanged and skipped by extraction. The worker
claims one job at a time, retries failures with exponential backoff up to
`BAG_JOB_MAX_ATTEMPTS`, and takes over jobs whose lease (`BAG_JOB_LEASE_SECONDS`)
expired after a crash. Originals are never modified by processing.

```sh
curl --fail-with-body -sS "http://localhost:8000/api/v1/items/$ITEM_ID/processing" \
  -H "Authorization: Bearer $BAG_TOKEN"
```

Each entry shows `processor`, `status` (`pending`, `running`, `succeeded`, `failed`
or `skipped`), `attempts`, a short `last_error` and timestamps. The item's
`processing_status` summarizes them: `queued`, `processing`, `ready`, `partial`
(some processor failed) or `failed`. Worker logs record job, item and processor IDs
but never content. If the worker is stopped, captures still succeed and remain
queued until it returns; `docker compose logs bag-worker` shows progress.

To run the processors again, for example after a failure or an update that adds
processors, call the reprocess endpoint. It returns the reset runs with HTTP 202 and
never duplicates a job that is still queued or running:

```sh
curl --fail-with-body -sS -X POST "http://localhost:8000/api/v1/items/$ITEM_ID/reprocess" \
  -H "Authorization: Bearer $BAG_TOKEN"
```

Items captured before this version are `ready` without runs. Schedule them, and any
processor added later, on the server; the default scope only touches processors that
never ran (this is how images captured before the `thumbnail` processor get their
thumbnails; no migration is needed, but the image must be rebuilt for Pillow and
the worker restarted), `--scope failed` retries failed runs and `--scope all`
reruns everything:

```sh
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api bag reprocess
```

The command prints how many items and jobs were scheduled and requires `--owner UUID`
when several users exist. `--kind text|url|file` limits it to items of one kind.
Reprocessing never changes originals or notes.

## Listing and search

List recent items newest first and page with the returned cursor; text items carry
an `excerpt` (at most 240 characters of plain text, `null` for other kinds); search covers
titles, original filenames, assigned tag names, notes, URLs and extracted text. Titles and
filenames rank above tags, tags above notes and URLs, and those above the body text; an
exact title or filename comes first. A filename is searchable by its parts, so `rechnung`
finds `rechnung-oktober-2026.pdf`, and tag changes apply immediately. The start of a word
is enough in titles, filenames, tags, notes and URLs (`urlaub` finds the tag `Urlaubstest`, `31`
finds `IMG_3109.webp`), and three or more characters match anywhere in a filename (`109`,
`mg_31`, `abrech`); the text of documents matches whole words only, one character matches
whole words only, and whole-word results always come before partial ones. Each result has a
snippet with the matched words between `«` and `»` and `matched_fields`, the list of
`title`, `filename`, `tag`, `note`, `url` and `content` in which a query word was found
(empty if the result was found by exclusion only). German and English words are stemmed
for items whose language was detected, so `Tasche` finds `Taschen` and `book` finds `books`.
Quotes, `OR` and a leading `-` work as in web search engines:

```sh
curl --fail-with-body -sS "http://localhost:8000/api/v1/items?limit=20" \
  -H "Authorization: Bearer $BAG_TOKEN"
curl --fail-with-body -sS -G "http://localhost:8000/api/v1/search" \
  --data-urlencode 'q=Tasche OR "local RAG"' --data-urlencode 'kind=text' \
  -H "Authorization: Bearer $BAG_TOKEN"
```

Both endpoints accept `kind`, `status`, `from` and `to` (timezone-aware capture
times), `tag`, `collection` and `trashed=true`. Listings omit `content` and `extracted_text`; fetch the
item by ID for those. Snippets are plain text that clients must escape before
rendering as HTML.

### Filters in the query

Filters can also be typed into the query itself (ADR-0038). A word `key:value` that is
understood becomes a filter, a leading `-` excludes, values with spaces go in quotes; every
other word, including a `key:value` that is not understood (a URL, `12:30`), stays text:

| Word | Meaning |
| --- | --- |
| `art:text`, `art:link`, `art:bild`, `art:dokument`, `art:datei`, `art:pdf` | kind (`kind:` works too) |
| `tag:steuer`, `tag:"Umzug 2026"`, `sammlung:Reise` | tag or collection, case ignored |
| `site:elster.de` | links on that host or a subdomain (`www.` ignored) |
| `jahr:2025`, `jahr:2025-03`, `nach:2025-06`, `vor:2026-01-15` | capture date: year, month or day |
| `ist:gemerkt`, `hat:notiz`, `hat:tag`, `hat:sammlung`, `hat:link` | pinned, has a note, tags, collections, links |
| `art:mail` | stored e-mails (ADR-0044) |
| `ist:fällig`, `ist:wiedervorlage` | due reminders, any reminder (ADR-0045) |
| `ist:offline`, `ist:verändert` | saved links the link watcher found gone or strongly changed |

Dates are read in the IANA time zone given as `tz` (the web UI sends the browser's), else
UTC. A query of filters only lists the matching items newest first. The response repeats
the text part as `text` and the recognised filters as `filters`, so clients can show them.
`GET /api/v1/search/facets?q=…` counts the hits (whole-word and partial) by kind, year, the
ten most frequent tags and sites; each entry carries the `token` that narrows to it. Saved
searches live at `/api/v1/searches` (list, create with `name` and `query`, `PATCH`,
`DELETE`), are unique by name per user and are part of the export.

A PDF that matched in its text names the first page holding a query word as `page`, and
its snippet comes from that page (ADR-0039); `GET /api/v1/items/{id}/pages/{n}` returns the
text of one page. PDFs extracted before this feature get page numbers after `bag reprocess`.

### Timeline

`GET /api/v1/timeline?year=2025&tz=Europe/Berlin` counts live items per local day of a year
(default: the current one) and per year overall; `GET /api/v1/timeline/on-this-day?tz=…`
lists up to five items per earlier year that were captured on today's day and month. The
web UI's "Zeitstrahl" shows the year as a heatmap, the months and "Heute vor einem Jahr";
a day or month opens as the search `am:2025-03-14` or `am:2025-03` (`am:` is the same
period filter as `jahr:`).

## Editing title, note and language

Send only the fields to change; `null` clears a field. Setting `language` to `de`
or `en` fixes the search stemmer and stops automatic detection from overriding
it; setting it to `null` lets detection run again on the next reprocess:

```sh
curl --fail-with-body -sS -X PATCH "http://localhost:8000/api/v1/items/$ITEM_ID" \
  -H "Authorization: Bearer $BAG_TOKEN" -H 'Content-Type: application/json' \
  --data '{"title":"Umzugsnotizen","user_note":"Bücherkisten zuerst","language":"de"}'
```

Content, kind and extracted text cannot be edited; originals stay as captured.

Tags and collections are plain names. Send the complete list you want on the
item; unknown names are created, and an empty list removes your assignments:

```sh
curl --fail-with-body -sS -X PATCH "http://localhost:8000/api/v1/items/$ITEM_ID" \
  -H "Authorization: Bearer $BAG_TOKEN" -H 'Content-Type: application/json' \
  --data '{"tags":["wohnung","todo"],"collections":["Umzug 2026"]}'
curl --fail-with-body -sS "http://localhost:8000/api/v1/tags" -H "Authorization: Bearer $BAG_TOKEN"
curl --fail-with-body -sS "http://localhost:8000/api/v1/items?tag=todo" \
  -H "Authorization: Bearer $BAG_TOKEN"
```

`GET /api/v1/tags` and `/api/v1/collections` list names with item counts;
`POST` with `{"name": "..."}` creates one ahead of time, `PATCH /api/v1/tags/{id}`
renames and `DELETE` removes a name with its assignments (items stay). Both
filters also work on `/api/v1/search`.

## Merkliste

Pin an item to keep it at hand on every device; pinning changes nothing about the item
itself. Both calls are safe to repeat, and the list is newest pin first:

```sh
curl --fail-with-body -sS -X PUT "http://localhost:8000/api/v1/items/$ITEM_ID/pin" \
  -H "Authorization: Bearer $BAG_TOKEN"
curl --fail-with-body -sS "http://localhost:8000/api/v1/pins" -H "Authorization: Bearer $BAG_TOKEN"
curl --fail-with-body -sS -X DELETE "http://localhost:8000/api/v1/items/$ITEM_ID/pin" \
  -H "Authorization: Bearer $BAG_TOKEN"
```

Listing and search also accept `pinned=true`. In the web UI use "Merken" in an entry's "⋯"
menu or item view, and the "Merkliste" page in the menu.

## Mentions

Type `[[` in the capture field or in an item's note: a list of recent items opens, two
letters search, and Enter or a tap inserts a mention such as `[[<id>|Stromvertrag]]`
([ADR-0046](docs/decisions/0046-mentions.md)). The mentioned item then lists the text under
"Erwähnt in", and the text shows the mention as a link. Mentions follow the note: delete the
`[[…]]` and the reference is gone. `GET /api/v1/items/{id}/mentioned-in` lists the
mentioning items.

## Wiedervorlage

"Erinnere mich in 2 Wochen": give an item a reminder in its view ("Morgen", "In 1 Woche",
"In 2 Wochen", "In 1 Monat" or a day; [ADR-0045](docs/decisions/0045-reminders.md)). Once
the time has passed, the item is due: the start page shows it on top with "Erledigt" and
"In 1 Woche", and `ist:fällig` finds it (`ist:wiedervorlage` finds every item with a
reminder). Nothing is sent; the reminder waits until you look.

```sh
curl --fail-with-body -sS -X PUT "http://localhost:8000/api/v1/items/$ITEM_ID/reminder" \
  -H "Authorization: Bearer $BAG_TOKEN" -H "Content-Type: application/json" \
  -d '{"at": "2027-03-01T08:00:00+01:00"}'
curl --fail-with-body -sS "http://localhost:8000/api/v1/reminders?due=true" \
  -H "Authorization: Bearer $BAG_TOKEN"
curl --fail-with-body -sS -X DELETE "http://localhost:8000/api/v1/items/$ITEM_ID/reminder" \
  -H "Authorization: Bearer $BAG_TOKEN"
```

## Links between items

Link two items to find one from the other (ADR-0030). A link has no direction and changes
neither item; linking again, from either side, keeps the first link, and unlinking is safe
to repeat:

```sh
curl --fail-with-body -sS -X PUT "http://localhost:8000/api/v1/items/$ITEM_ID/links/$OTHER_ID" \
  -H "Authorization: Bearer $BAG_TOKEN"
curl --fail-with-body -sS "http://localhost:8000/api/v1/items/$OTHER_ID/links" \
  -H "Authorization: Bearer $BAG_TOKEN"
curl --fail-with-body -sS -X DELETE "http://localhost:8000/api/v1/items/$ITEM_ID/links/$OTHER_ID" \
  -H "Authorization: Bearer $BAG_TOKEN"
```

Trashed items keep their links hidden until they are restored.

## Link cards

Saved links get a card from the page's own Open Graph, JSON-LD, canonical and meta hints
(ADR-0031): the feed shows the page description and site, the item view a "Seite" card,
and under the title where it came from. Nothing else is fetched for it, and images are not
loaded. A title you change or clear is yours: reprocessing never fills it again. Links saved
before this version get their card after `POST /api/v1/items/{id}/reprocess` (or
"Erneut verarbeiten" in the item view); for all of them at once, run
`bag reprocess --kind url --scope all` on the server (this fetches every saved link again). In the web UI the item view
has a "Verknüpft" section: "Verknüpfen…" searches and links several items at once, and
"Lösen" removes a link with undo.

## Trash and restore

Deleting moves an item to the trash: it vanishes from listings, search, detail and
download, but nothing is removed from the database or storage. Restore brings it
back unchanged. Both calls are safe to repeat:

```sh
curl --fail-with-body -sS -X DELETE "http://localhost:8000/api/v1/items/$ITEM_ID" \
  -H "Authorization: Bearer $BAG_TOKEN"
curl --fail-with-body -sS "http://localhost:8000/api/v1/items?trashed=true" \
  -H "Authorization: Bearer $BAG_TOKEN"
curl --fail-with-body -sS -X POST "http://localhost:8000/api/v1/items/$ITEM_ID/restore" \
  -H "Authorization: Bearer $BAG_TOKEN"
```

Permanent removal happens in two steps. `bag purge` deletes items that have been
in the trash longer than `BAG_TRASH_RETENTION_DAYS` (default 30); `bag gc`
afterwards removes stored files no item references any more, plus temporary files
left by crashes. The worker runs both automatically every
`BAG_MAINTENANCE_INTERVAL_HOURS` (default 24; set `0` to leave it to cron). Preview
or trigger them by hand with the commands below (`--dry-run` shows what would go):

```sh
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api bag purge --dry-run
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api bag purge
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api bag gc
```

`bag gc` briefly pauses captures while it deletes a batch and skips files younger
than one hour (`--min-age-hours`). Purged items cannot be restored; take a backup
first if in doubt. `bag purge` also drops finished job rows older than
`BAG_JOB_RETENTION_DAYS` (default 7); processing state per item is unaffected.

## Try URL capture

In <http://localhost:8000/docs>, authorize and try `POST /api/v1/capture/url`:

```json
{
  "url": "https://example.org/article?topic=memory#notes",
  "user_note": "Read this later"
}
```

Use the returned ID with `GET /api/v1/items/{item_id}`. Both `content` and
`source_url` contain the exact URL as entered. Optional source, capture timestamp
and retry keys work as for text/file capture. Only absolute HTTP(S) URLs up to
8192 characters are accepted; whitespace, controls and backslashes are rejected.
URLs are stored exactly as entered and never normalized. The worker then fetches
the page: it resolves the host, refuses private, loopback and link-local addresses,
connects only to the checked address, follows up to five re-checked redirects and
reads at most `BAG_FETCH_MAX_BYTES` (5 MiB). The page is kept as a snapshot, its
title fills an empty `title`, and HTML or plain text becomes searchable
`extracted_text`. The stored page is available as a download at
`GET /api/v1/items/{id}/snapshot` (always an attachment, never rendered by the
API). A refused destination is reported as `skipped` in the `url_fetch` run, not
as an error. Set `BAG_FETCH_URLS=false` to keep the worker
offline; the only outbound requests Bag ever makes are this GET to the saved URL's
own host, the page's images, styles and fonts for its archive (below), and, rarely, the
same GET again from the link watcher.

Every saved HTML page also gets a standalone archive (ADR-0043): one HTML file with its
images, stylesheets and fonts inlined, scripts, frames and event handlers removed and a
policy inside that blocks every load. "Archiv ansehen" shows it in the sandboxed preview;
`GET /api/v1/items/{id}/archive` downloads it. By default only resources from the page's
own site are fetched (`BAG_ARCHIVE_PAGES=same-site`); `all` also fetches from CDNs and
other hosts, which then see the request; `off` makes no archive. At most
`BAG_ARCHIVE_MAX_RESOURCES` (80) resources and `BAG_ARCHIVE_MAX_BYTES` (20 MiB) per page.
Run `bag reprocess --kind url --scope all` to archive links saved earlier.

The link watcher (ADR-0041) runs with the worker's daily maintenance: links not
checked for `BAG_LINK_CHECK_DAYS` (30) are fetched again, at most
`BAG_LINK_CHECK_BATCH` (40) per day, one per host with a pause between. A page that
answers 404/410 is marked "Seite offline" at once, one that failed three checks in a
row as unreachable, and one whose words overlap the saved text by less than half as
"Seite verändert". The saved snapshot and text are never replaced; the item shows
"Archivierte Fassung anzeigen". `ist:offline` and `ist:verändert` find such links;
`bag check-links [--limit N]` checks due links at once; `BAG_LINK_CHECK_DAYS=0` turns
the watcher off.

## Try file capture

Compose creates a persistent `bag-storage` volume automatically. New environment
options have defaults, so an existing `.env` continues to work. In
<http://localhost:8000/docs>, authorize with
your token, open `POST /api/v1/capture/file`, choose **Try it out**, select a file
and leave `metadata` as `{}`. Execute, then use the returned ID in
`GET /api/v1/items/{item_id}/content` to download the original.

The multipart fields are `file` and optional `metadata` (a JSON string):

```sh
read -r -s BAG_TOKEN
export BAG_TOKEN
CAPTURE_ID=$(python3 -c 'import uuid; print(uuid.uuid4())')
curl --fail-with-body -sS http://localhost:8000/api/v1/capture/file \
  -H "Authorization: Bearer $BAG_TOKEN" \
  -H "Idempotency-Key: $CAPTURE_ID" \
  -F 'file=@/path/to/document.pdf' \
  -F 'metadata={"user_note":"For later","source":"api"}'
# Replace ITEM_ID with the returned ID and choose a new output filename.
curl --fail-with-body http://localhost:8000/api/v1/items/ITEM_ID/content \
  -H "Authorization: Bearer $BAG_TOKEN" --output downloaded-original.pdf
unset BAG_TOKEN
```

Files are limited to 50 MiB by default (`BAG_MAX_UPLOAD_BYTES`); empty files are
allowed. Metadata supports the same note, source, capture time and retry key as text.
File signatures determine the stored MIME type; unrecognized formats fall back to
`application/octet-stream`, and the worker later reclassifies strict UTF-8 text as
`text/plain` with its content in `extracted_text`. The client MIME and filename
extension are ignored. Downloads always use an attachment with `nosniff`, even for
recognized images or HTML.

Files with equal bytes share physical storage, while separate captures keep their
own notes and filenames. Keys are shared across text/URL/file routes: a reused key
returns the original capture. Text items still expose originals in their JSON
`content`; the download endpoint currently serves file blobs only.

To verify persistence, capture a file, run the following, then download the same
ID and compare it to the original with `cmp original.pdf downloaded-original.pdf`:

```sh
docker compose --env-file .env -f deploy/compose/compose.yaml restart postgres bag-api bag-worker
docker compose --env-file .env -f deploy/compose/compose.yaml up -d --wait
```

## Web UI

The web app runs as the `bag-web` service on <http://localhost:8080> (`BAG_WEB_PORT`)
and proxies the API on the same origin. It offers login, a feed, search, capture
of text, links and files with an optional thought, item details with original
download, editing of title, note, tags, collections and search language,
processing state, image previews (feed cards, search results and the detail view
use only the authenticated thumbnail endpoint, with readable fallbacks), the trash with restore, client token management, filters by
kind, tag, collection and date, and a page to rename or delete tags and
collections ("Tags & Sammlungen"). The layout is mobile-first: a compact menu on
phones, capture and search first, filters in a collapsible section. Press `/` to jump to
the search box. Paste (`Strg+V`/`⌘V`) an image or file to save it at once, or use the
"Einfügen" button; pasted text lands in the capture box. The "⋯" menu of a feed entry and
the item view open, download, copy or share it. Build and start it after
setting a password:

```sh
docker compose --env-file .env -f deploy/compose/compose.yaml up -d --build bag-web
```

The app installs as a PWA: a service worker caches the shell and hashed assets so
the UI opens offline (API data is never cached). On supported Android browsers,
the installed app is configured as a share target (device testing is still pending).
A shared link or text lands in the capture box; shared
files are parked by the service worker and uploaded when you press "In die
Tasche", so you can add a thought first. Fetched pages can be previewed inside the
item view in a sandboxed frame that blocks scripts and every network request.

Without a connection nothing typed or picked in the capture form is lost (ADR-0035):
each save is first stored on the device, in the same browser storage as pending shares,
and sent from there. If the server does not answer, the form is cleared and the feed shows
"n warten auf Verbindung". Waiting captures are sent when the app opens, when the browser
comes back online, a few seconds after a failed try, every 30 seconds and on "Jetzt senden". A resend reuses the capture ID,
so it never stores twice. A capture the server refuses keeps its reason in that list.
Waiting and refused captures go away only when you discard them, after a confirmation.

iOS has no web share target. The iOS Shortcut "In die Tasche" fills the gap: it saves from
the share sheet of any app, or from the clipboard or dictation, with a capture-only token.
[`clients/ios-shortcut/README.md`](clients/ios-shortcut/README.md) explains how to build it
step by step; `tests/test_ios_shortcut.py` pins the requests it sends.

For frontend development run `npm ci && npm run dev` in `apps/web` (Node 22); the
dev server proxies `/api` to <http://127.0.0.1:8000>. With plain http on
localhost set `BAG_COOKIE_SECURE=false`, otherwise the browser drops the cookie.

## Web login

The web UI signs in with a username and password instead of a bearer token. Set
them once on the server (the prompt hides input; `--stdin` reads one line for
automation with a secret manager). Passwords need at least 10 characters:

```sh
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api \
  bag password set --username atlas
```

`POST /api/v1/session` with `{"username": ..., "password": ...}` and the header
`X-Bag-Csrf: 1` sets an `HttpOnly` session cookie; every later state-changing
request from the browser must send that header as well. `GET /api/v1/session`
shows who is signed in, `DELETE` signs out. Tokens for clients are managed at
`/api/v1/tokens` and only with a session, never with another token. Behind a
plain-http development setup set `BAG_COOKIE_SECURE=false`; in production keep the
default and terminate TLS at the reverse proxy. Setting a new password signs out
all sessions.

## Browser extension

`apps/extension` is a Manifest V3 extension for Chromium-based browsers and Firefox
(ADR-0037). Its context menu, toolbar button and Alt+Shift+B save the page, a link, the
selection (as a quote, linked to its page) or an image, with a token from the **Token**
page. Build it with `npm ci && npm run build` in `apps/extension` and load `dist/` unpacked;
see [`apps/extension/README.md`](apps/extension/README.md).

## Linux: Bag Shelf for DMS

On Niri with DankMaterialShell, the `bagShelf` bar widget takes dropped files, links and
text, typed thoughts and the clipboard, and lists what was saved last
([`clients/dms-shelf`](clients/dms-shelf/README.md), ADR-0048). It works through `bagc`.
A prototype: its test plan is in the plugin's README.

## Command-line client

`bagc` saves text, links and files and finds them again from the terminal, using only the
public API and a token (ADR-0036). It is a separate, dependency-free package:

```sh
pipx install ./clients/cli
bagc login --url https://bag.example.org
echo "Idee" | bagc add && bagc add rechnung.pdf && bagc find rechnung
```

Details, token storage and exit codes: [`clients/cli/README.md`](clients/cli/README.md).
`bagc mcp` serves the Bag read-only to AI assistants such as Claude Desktop and Claude Code
over the Model Context Protocol ([ADR-0047](docs/decisions/0047-mcp-server.md)); use a token
with only the read scope.

## Token administration and recovery

Run these commands on the server, using access to the Compose deployment. They do
not require an existing bearer token. After updating the image with `up -d --build`:

```sh
# Create a separate token for a client; plaintext appears once in the JSON output.
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api \
  bag token create --name laptop

# A token that may only save (phone shortcut, browser extension, scripts), valid 90 days.
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api \
  bag token create --name iphone --scope capture --expires-days 90

# List IDs, names and creation/use/revocation timestamps, never secrets or hashes.
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api \
  bag token list

# Replace TOKEN_ID with an ID from the list, not the bearer secret.
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api \
  bag token revoke TOKEN_ID

# Lost all tokens? Create a new credential for the existing user and data.
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api \
  bag token recover
```

Save each newly printed `token` in a password manager. Recovery does not replace
the user, alter captures or revoke other tokens. If a token might be compromised,
explicitly revoke its ID after recovering access. Revoking the last active token
is allowed because server-side recovery remains available. Repeating revocation
is harmless; repeating create/recover creates another token, so these commands are
not idempotent. If output was lost, list the tokens, revoke the unused ID and create
another. Re-running `bag init` does not recover a token.

The sole MVP user is selected automatically. If multiple users exist, all four
commands require `--owner UUID`; a mismatched owner cannot revoke another user's
token. With no user, run `bag init` first. These are privileged server administration
commands, not public recovery endpoints or client-side database access. Signed in
with a password, the web UI manages tokens too (**Token** page).

### Token scopes and expiry

Each token carries scopes (ADR-0034): `capture` may only save
(`POST /api/v1/capture/*`), `read` may also search, list and download, `write` may
change, link, trash and restore. Without `--scope`, a token gets all three; repeat
`--scope` to narrow it. The web form preselects "Nur einstecken" (capture only), the
right choice for a phone shortcut, the browser extension or a script. A token without
the needed scope gets 403 naming the missing scope; `GET /api/v1/session` shows a
token's scopes. `--expires-days N` (or the date in the web form) makes a token stop
working after that time, like a revoked one. Tokens created before migration
`0011_token_scopes` keep all scopes and never expire.

## Development and checks

Install Python 3.12+ and uv:

```sh
uv sync --frozen
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest -m 'not integration'
uv build
```

For the full suite, start PostgreSQL as above and create a separate test database once:

```sh
docker compose --env-file .env -f deploy/compose/compose.yaml exec postgres \
  sh -c 'createdb -U "$POSTGRES_USER" bag_test'
export BAG_TEST_DATABASE_URL=postgresql://bag:bag-local-dev@127.0.0.1:5432/bag_test
uv run pytest
```

Adjust the URL when credentials differ from `.env.example`. Tests clear Bag tables
and require the database name to end in `_test`. Never use the application database.
Without the variable integration tests skip. CI always runs the full PostgreSQL 17
suite, lint, strict type checking, Python packaging, the container builds, the web
tests and build, and `scripts/e2e.sh`: a smoke test that starts a disposable
Compose stack under its own project name and ports, signs in through the web
proxy, captures text, a private URL and a file, waits for processing, searches,
downloads, trashes, restores, exports and tears everything down. Run it locally
with Docker available; it never touches the `bag` project's volumes.

`sh scripts/e2e.sh --browser` then runs the Playwright browser tests (`apps/web/e2e`)
against the same stack: Firefox and Chromium on a desktop, and WebKit with an iPhone
viewport, touch and user agent for the phone layout. They run inside the official
Playwright image of the version pinned in `apps/web/package.json`, so the host needs only
Docker and `npm ci` in `apps/web`. They cover saving and finding texts (also without
accents), pasting an image next to typed text, the ⋯ menu by keyboard and touch, the
Merkliste with undo and on a second signed-in browser after a reload, partial filename
hits, sideways overflow from 320 to 1280 px, the two-line excerpt clamp, a save whose
answer is lost (warning, then saving again creates no duplicate), a save after the session
ended elsewhere (visible error, text kept), image previews that appear in the feed
without a reload and in the detail view, and the Web Share Target through the real
service worker: a shared link with its title saved once, a shared text with a file that
waits on the device across a reload, and a pending share discarded only after the
confirmation. Playwright cannot open a share sheet, so these tests submit the same
multipart form to `/share` that the operating system sends.
With `E2E_KEEP=1` the stack stays up and the script prints `E2E_BASE_URL`, `E2E_USER` and
`E2E_PASSWORD` for repeated runs (`npx playwright test` in `apps/web`). WebKit is not
iOS: the installed PWA, safe areas, the iOS keyboard, photo picker, paste bubble, share
sheet and VoiceOver still need a real iPhone. CI runs the browser tests too and keeps the
Playwright traces of a failed run as a build artifact for a week.

`sh scripts/e2e.sh --restart` (CI runs it together with `--browser` and `--backup`) proves recovery with
real processes (vision V-08, ADR-0008): with a five-second job lease it captures 20 images
and PDFs while the worker is down, leaves five jobs "running" under a dead worker's lease,
kills the restarted worker with SIGKILL while it holds a job, kills the API and then the
database in the middle of 30 captures each with fixed `Idempotency-Key`s, restarts
everything and retries every capture with its key. It then requires exactly one item per
key, every capture acknowledged before a kill still present, every job finished (the dead
leases taken over), no second thumbnail, text from every PDF and a clean `bag fsck`.

Behind a TLS-intercepting proxy (a company proxy or a sandboxed cloud session) the image
builds fail when `uv` and `npm` download packages. Point `E2E_CA_CERT` at a PEM file with
the proxy's CA: the script then derives each base image with that CA trusted, builds
against the derived images and tags the results `bag-e2e-api:ca` and `bag-e2e-web:ca`, so
the Dockerfiles and the normal `bag-api:local` images stay untouched. In a Claude Code
cloud session, start Docker first and use the session's bundle:

```sh
dockerd > /tmp/dockerd.log 2>&1 &
E2E_CA_CERT=/root/.ccr/ca-bundle.crt sh scripts/e2e.sh --browser
```

`tests/test_export_scale.py` proves that an export survives a move to an empty Bag: it
generates items of every kind (shared originals, page snapshots, thumbnails, trash,
Merkliste, tags with provenance, collections, both link shapes, awkward Unicode) with SQL,
exports, empties the database and storage, imports, and compares every exported table row
by row (including the search columns), every object by hash and a few searches; a second
import must change nothing. CI uses 500 items; run the large variant locally with
`BAG_ROUNDTRIP_ITEMS=10000 uv run pytest tests/test_export_scale.py`. Membership rows of
tags and collections are exported without their own ID and timestamp (ADR-0014), so the
test ignores those two columns.

### Supply chain

`.github/dependabot.yml` asks for weekly version updates of the Python lock (uv), the web
app (npm), the GitHub Actions, the Dockerfile base images and the Compose PostgreSQL
image, grouped per ecosystem for minor and patch updates. Actions are pinned to a commit
SHA (with the version as a comment) and images to a digest (`name:tag@sha256:…`), so a
moved tag cannot change a build; Dependabot updates both. CI fails on known
vulnerabilities in runtime dependencies (`pip-audit` against the exported lock,
`npm audit --omit=dev --audit-level=high`) and only reports those in development
dependencies. Nothing is merged automatically. Run the same audits locally:

```sh
uv export --frozen --no-dev --no-emit-project --format requirements-txt -o /tmp/req.txt
uvx pip-audit --strict --disable-pip --require-hashes -r /tmp/req.txt
(cd apps/web && npm audit --omit=dev --audit-level=high)
```

`scripts/search_bench.py` times searches and a large tag rename on a synthetic Bag in a
disposable database whose name ends in `_bench` or `_test` (ADR-0026):

```sh
uv run python scripts/search_bench.py postgresql://bag:bag-local-dev@127.0.0.1:5432/bag_bench --items 30000
```

`tests/test_search_quality.py` measures search quality on golden queries (Recall@10 and
MRR on an invented corpus) and fails when any query finds its relevant items worse than
`tests/search_quality/baseline.json`; see [`tests/search_quality/README.md`](tests/search_quality/README.md).

For host-based development, with PostgreSQL running and `.env` configured, run the
API and, in a second terminal, the worker:

```sh
uv run bag migrate
uv run bag init
uv run uvicorn bag.api:create_app --factory --reload --no-access-log
uv run bag worker
```

## Export

`bag export <dir>` writes a complete, offline-readable copy of one user's Bag into
an empty directory: `manifest.json`, `items.jsonl` (including trashed items and
text originals), `blobs.jsonl`, `tags.jsonl`, `collections.jsonl`,
`relations.jsonl`, `processing_runs.jsonl`, `saved_searches.jsonl` and `objects/<sha256>` for every stored
original. Every object is verified against its hash while copying; a corrupt
original aborts the export. With Compose, export into a mounted host directory:

```sh
mkdir -p ./export && docker compose --env-file .env -f deploy/compose/compose.yaml run --rm \
  -v "$PWD/export:/export" bag-api bag export /export/$(date +%Y-%m-%d)
```

The format is versioned (`version: 1`) and documented in
`docs/decisions/0014-export-format.md`. `bag import <dir>` reads it back into the
current user: every object is verified against its hash before anything is
written, rows are inserted only where their ID is missing (so repeating an import
changes nothing), and an ID that belongs to another user aborts the import.
Imported `thumbnail` objects are additionally decoded in resource-limited child
processes; thumbnails that are not valid, decodable WebP thumbnails are left out
(reported as `invalid_thumbnails`, the originals are unaffected) and come back with
`bag reprocess`. Trashed items stay trashed. Run `bag reprocess` afterwards if the export came from
an older version with fewer processors. The export is not a substitute for the
database dump plus storage archive described below, but it is the portable copy
you can read without Bag of Holding:

```sh
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm \
  -v "$PWD/export:/export" bag-api bag import /export/2026-09-26
```

## Mail to the Bag

Forward a mail, and it lands in the Bag ([ADR-0044](docs/decisions/0044-mail-to-the-bag.md)).
The worker reads one IMAP folder over TLS every five minutes; point a forwarding address or
a server-side filter rule at that folder. Only mail from the addresses in
`BAG_MAIL_ALLOWED_SENDERS` is stored; nothing is read until that list, host, user and
password are set. Use an app password for a mailbox that is only for this.

```sh
BAG_MAIL_IMAP_HOST=imap.example.org
BAG_MAIL_IMAP_USER=bag@example.org
BAG_MAIL_IMAP_PASSWORD=app-password
BAG_MAIL_IMAP_FOLDER=Bag
BAG_MAIL_ALLOWED_SENDERS=me@example.org, me@work.example
```

Each mail becomes an item with the original `.eml`, its subject as title and its sending
date as capture time; sender, subject and body are searchable, and `art:mail` finds mail
items. Attachments, and mails forwarded as attachments, become their own items, linked to
the mail. The HTML view shows the mail in the sandboxed preview without loading remote
images. Mail is marked read afterwards, never deleted. `bag mail-fetch` reads the folder
at once and prints counts (stored, rejected senders, too large).

## Import from other apps

`bag import --from FORMAT PATH` brings in collections from other apps, once
([ADR-0042](docs/decisions/0042-legacy-imports.md)). Every entry becomes an ordinary item
with its original date as capture time, its title, tags and folder (as a collection), and
`import:<format>` as source; attachments become their own items, linked to their note.
Running the same import again creates nothing twice. `--dry-run` only counts.

| `--from` | What to export and pass |
| --- | --- |
| `bookmarks` | Firefox, Chrome, Edge or Safari: "Export bookmarks to HTML" |
| `pocket` | Pocket's export (`part_000000.csv`, or the older `ril_export.html`) |
| `raindrop` | Raindrop.io: Settings → Backups → CSV |
| `instapaper` | Instapaper: Settings → Export → CSV |
| `keep` | Google Takeout with Keep; pass the `Takeout/Keep` folder |
| `evernote` | Evernote: export a notebook as `.enex` |
| `markdown`, `obsidian`, `apple-notes` | a folder of `.md`, `.txt` or `.html` notes (Obsidian vault, Apple Notes exported with an export tool) |
| `telegram` | Telegram Desktop: export "Saved Messages" as JSON; pass the folder with `result.json` |

```sh
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm \
  -v "$PWD/old:/old:ro" bag-api bag import --from pocket /old/part_000000.csv --dry-run
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm \
  -v "$PWD/old:/old:ro" bag-api bag import --from pocket /old/part_000000.csv
```

The result lists how many entries were read, created, already present, attachments,
invalid (with the first 20 named, e.g. a `javascript:` bookmark) and too large. Imported
links are fetched one after the other by the worker, which takes a while for thousands of
bookmarks.

## Integrity check

`bag fsck` checks that every stored original, snapshot and thumbnail is still on disk and
still matches its SHA-256 ("bit rot"), and reports stuck processing, items missing from the
search index, unreferenced objects and leftovers of interrupted uploads. It only reports;
it never deletes or repairs anything. The exit code is 0 for ok, 1 for warnings, 2 for
critical damage (missing or corrupt objects: restore them from a backup) and 3 if the check
could not run, so cron or monitoring can act on it:

```sh
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api bag fsck
# re-hash only a tenth of the objects (the window moves daily), machine-readable report
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api \
  bag fsck --sample 0.1 --json
```

The worker runs the same check after its daily purge and gc with `BAG_FSCK_SAMPLE=0.1`, so
every object is re-hashed at least every ten days; look for `fsck_completed` and
`fsck_finding` in the worker log. See [ADR-0032](docs/decisions/0032-integrity-check.md).

## Deployment and backup

Configuration is documented in [`.env.example`](.env.example). Replace development
credentials before deployment; use URL-safe database passwords (or percent-encode
credentials in URLs). API and database ports bind to loopback. Remote access needs
a TLS reverse proxy with request size/time limits. No telemetry or external content
services are used.

Data lives in `bag_postgres-data` (database/text) and `bag_bag-storage` (original
files). Custom Compose project names change these volume prefixes. Stop API and
worker writes during backup and copy **both** the dump and storage archive. Keep
`.env` separately and securely. Use new backup filenames for each snapshot:

```sh
docker compose --env-file .env -f deploy/compose/compose.yaml stop bag-api bag-worker
docker compose --env-file .env -f deploy/compose/compose.yaml exec -T postgres \
  sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > bag.dump
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm --no-deps -T bag-api \
  tar -C /data/storage -cf - . > bag-storage.tar
docker compose --env-file .env -f deploy/compose/compose.yaml up -d bag-api bag-worker
```

`scripts/backup.sh` does exactly this and adds what a restore needs to be checked
(ADR-0033): it writes `<root>/bag-backup-<UTC timestamp>/` with `bag.dump`,
`bag-storage.tar`, `counts.json` (rows per table, stored objects, schema revision) and
`SHA256SUMS`, readable only by its owner, and restarts API and worker even if a step fails.
`scripts/restore-drill.sh` proves that a backup restores: it checks the checksums, restores
into a disposable Compose project with its own name, ports and volumes (your Bag is not
touched), runs `bag migrate` and a full `bag fsck`, compares the row counts and downloads
three random originals through the API, comparing their SHA-256, then removes everything.
Run both from the repository root on the server, e.g. the backup nightly and the drill
monthly from cron or a systemd timer:

```sh
sh scripts/backup.sh /srv/backups/bag
sh scripts/restore-drill.sh "$(cat /srv/backups/bag/LATEST)"
```

The scripts never delete old backups and do not copy them off the machine; use your backup
tool for retention, encryption and the off-site copy (for example `restic backup` of the
backup root). CI runs backup and drill against the e2e stack (`scripts/e2e.sh --backup`).

To restore by hand, restore into an empty replacement database with `pg_restore`, and
extract the matching archive into an empty replacement storage volume, owned by UID 10001.
Preserve paths and bytes; verify downloads before switching services. Neither component alone is a
complete backup. `docker compose down` preserves data; `down -v` destroys volumes.
For updates: back up, build, explicitly run `bag migrate`, then recreate API/worker
with the quickstart commands. Tokens remain valid across restarts; use the server-side
recovery command above if the plaintext credential was lost. Stopping the worker
during a backup is safe: a job interrupted mid-run is retried after its lease expires,
and queued jobs wait (`scripts/e2e.sh --restart` tests this with SIGKILL).

## Planned stack

Python 3.12+ with FastAPI, PostgreSQL 17 for data, full-text search and the job queue, content-addressed object storage (filesystem or S3-compatible), a small TypeScript PWA, and a GTK4 Linux client. Details and reasons are in the spec.

## License

MIT, see [`LICENSE`](LICENSE).

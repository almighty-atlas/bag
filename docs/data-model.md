# Data model as built

Migration `0001_foundation` creates the tables below; `0002_jobs` adds `job`,
`0003_active_job` its unique active-job index, `0004_sessions` the web login
columns and `session` table, `0005_search_fields` the trigger-maintained weighted
search vector, `0006_search_partial` the head vector and filename trigram index
for prefix and substring search, `0007_search_followups` accent folding, URL words and
the `search_names` substring keys, `0008_pinned` the Merkliste column, `0009_fold_text`
the accent-free words of the extracted text, `0010_neutral_links` the link constraints
and `0011_token_scopes` token scopes and expiry (all below). All
have server-generated UUIDv7 primary keys. Timestamps use `timestamptz`; API
connections use UTC. `user` is the ownership root; every other table has `owner_id`.

| Table | Purpose and constraints |
| --- | --- |
| `user` | Ownership root: ID, display name, creation time, unique nullable `username`, argon2id `password_hash` |
| `api_token` | Owner, name, unique SHA-256 token hash, scopes, optional expiry, creation/use/revocation times |
| `session` | Owner, unique SHA-256 hash of the cookie token, creation, last-seen, expiry and revocation times |
| `item` | Original content, source, kind, note, capture key, hash, status, timestamps, deletion marker and extraction fields |
| `blob` | Item, role (`original`, or derived `snapshot`, `archive` and `thumbnail`, one row per derived role), SHA-256, size, MIME and hash-derived path |
| `processing_run` | Unique owner/item/processor, status, attempts, error and run times |
| `job` | Queue entry per owner/item/processor: status, attempts, limit, `run_after`, lease expiry and worker ID |
| `tag` | Owner-scoped unique tag name |
| `item_tag` | Unique owner/item/tag assignment, provenance and confidence |
| `collection` | Owner-scoped unique collection name |
| `item_collection` | Unique owner/item/collection membership |
| `relation` | Owner-scoped item pair and relation kind, provenance, confidence, metadata |
| `saved_search` | Owner-scoped unique name (1–100 characters) and query text (1–500 characters) in the search language (ADR-0038, migration `0012_saved_searches`) |

Composite `(owner_id, id)` keys and matching foreign keys prevent cross-owner
associations. Tag provenance lives on each assignment, allowing user/system/AI
assignments of the same vocabulary without confusing their origins. Names are
trimmed, 1–100 characters without control characters, unique per owner and
case-sensitive; they are created on first use and never deleted yet. API edits
write `created_by = user` and replace only user assignments.

Token administration uses the `api_token` table. Migration `0011_token_scopes` adds
`scopes` (a non-empty subset of `capture`, `read`, `write`; default all three, so older
tokens keep full access) and an optional `expires_at`, after which authentication
rejects the token like a revoked one (ADR-0034). New tokens carry UUIDv7 IDs and names of 1–200 characters without ASCII control characters.
Names need not be unique. Secrets contain 256 random bits and are stored only as
SHA-256 hashes. `last_used_at` updates during authentication; `revoked_at` records
the first revocation and is preserved on repeats. Revoked rows remain visible to
server administrators. Recovery creates another row for the same owner, including
when all old tokens are revoked; it never changes item ownership or old token hashes.

`item.content` preserves original text separately from `extracted_text`. Whitespace,
newlines and Unicode are not normalized. NUL and invalid Unicode scalar values are
rejected because PostgreSQL UTF-8 text cannot represent them. `content_hash` is
SHA-256 of the original UTF-8 bytes. A new capture of equal text creates another
item and a system `duplicate_of` relation to the first live match.

URL capture uses the existing schema: `kind = url`, `content` preserves the original
URL, and `source_url` initially contains the same unchanged string. The hash is of
the original UTF-8 bytes, not a normalized URL or fetched page. MIME stays NULL,
and no blob is created. GET includes nullable `source_url` for all kinds. Future
enrichment must not overwrite `content`. Equal hashes across capture kinds can
produce duplicate relations under the common capture contract.

File capture uses the existing schema. `item.content` is NULL, `original_filename`
keeps the untrusted display name, `content_hash` hashes the exact bytes, and one
`blob` row has `role = original`. MIME derives from content signatures at capture
and again during processing; recognized images/PDFs use `kind = image/document`,
others use `file`, including UTF-8 text files (`mime_type = text/plain`, kind `file`).
Multiple owner-scoped blob rows may reference one immutable physical object. Access
always requires an owned, live item; knowing a hash is not sufficient to download it.
Integrity failures do not replace or erase originals. The item API includes
nullable `original_filename`, including NULL for existing text captures.

`(owner_id, client_capture_id)` is unique; multiple NULL keys are permitted. Replays
keep original content, notes and timestamps, including for trashed items. They never
restore or recreate an item. `captured_at` defaults to insertion time; supplied
values require a timezone. `created_at` is server-set. Processing updates
`updated_at` whenever it changes enrichment columns or the derived status; user
edits of `title` (up to 500 characters), `user_note` and `language` do too.

## Processing rows

Capture inserts, in its own transaction, one `processing_run` (`pending`, zero
attempts) and one `job` (`queued`, `max_attempts` from `BAG_JOB_MAX_ATTEMPTS`) for
each registered processor, and sets `item.processing_status = queued`. `job` rows
are queue entries: `run_after` delays retries, `lease_expires_at` is set exactly while
`running` (a CHECK constraint enforces this) and `worker_id` names the claimant.
Partial indexes cover queued jobs by `run_after` and running jobs by lease expiry,
and a partial unique index allows at most one queued or running job per owner, item
and processor. Job rows are kept after completion for auditing; nothing deletes them yet.
Reprocessing upserts the run back to `pending` with zero attempts and adds a job
unless an active one exists.

`processing_run` is the state clients read: `status`, `attempts` (mirrors the job),
`last_error` (bounded to 500 characters, only processor-chosen messages or exception
class names), `started_at` of the latest attempt and `finished_at` of the final
outcome. A retry returns the run to `pending` with `last_error` kept and
`finished_at` cleared. `item.processing_status` is recomputed from the runs in SQL
after every claim and finalize; the CHECK values `queued`, `processing`, `ready`,
`partial` and `failed` follow spec section 7.

Processors may write only `mime_type`, `kind`, `extracted_text` and `language`,
default `title` where it is NULL, add non-original blob rows (one per role,
replaced on rerun), and merge a per-processor object into `item.metadata`
(`text_extract.truncated` and `extracted_bytes`; `language.detected`;
`url_fetch.final_url`, `status`, `redirects`, `size_bytes`, `fetched_at`, `page`,
`archive` (resource counts, size and scope, ADR-0043) or `skipped` with the reason;
`ocr.engine`, `languages`, `words`, `confidence` for images and
`pdf_text.ocr_pages` / `ocr_skipped` for scanned PDF pages, ADR-0040). They never modify
`content`, `user_note`, blobs or relations, nor a `title` the user set or cleared.
`url_fetch.page` (ADR-0031) holds the saved page's own hints as bounded plain text:
`title`, `description`, `site_name`, `page_type`, `canonical_url`, `author`,
`published` and `origins` (field to hint, e.g. `og:title`). `metadata.fields.<column>`
records who set a field: `{"source": "user", "at", "cleared"}` from a `PATCH`, or
`{"source": "url_fetch", "origin", "at"}` when a processor default filled it. A default
is applied only to an empty column without a `user` source, so a cleared or changed
title is never filled again. Summaries expose `link_description` (300 characters) and
`link_site` of `url` items; item detail exposes `link` and `field_sources`. `extracted_text` is bounded to
1 MiB; when its search vector would exceed PostgreSQL's tsvector limit,
the run fails permanently and `extracted_text` stays NULL. `language` holds ISO
639-1 `de` or `en` and selects the stemming configuration of `search_vector`; the
reserved marker `metadata.language.user = true` means the value was chosen by the
user and detection must leave it alone.

`metadata.mail_text` (ADR-0044) holds a stored mail's `sender`, `sender_name`,
`recipients`, `subject`, `date`, attachment names and `html`; mail items have
`source = 'mail'` and a UUIDv5 `client_capture_id` of the Message-ID.
`metadata.link_check` is written by the link watcher (ADR-0041), not by a processor:
`status` (`ok`, `changed`, `gone`, `unreachable`, `failing`, `skipped`), `checked_at`,
`since` (or `failing_since`), `http_status`, `similarity`, `final_url`, `failures`. It
never bumps `updated_at`. Items imported from other apps (ADR-0042) carry
`source = 'import:<format>'` and a UUIDv5 `client_capture_id` of format and source key.

Duplicate relations always target a root item, one that is not itself the source
of a `duplicate_of` relation, because `created_at` is the transaction start time
and concurrent captures could otherwise pick a duplicate as the earliest row.

Items captured before `0002_jobs` keep `processing_status = ready` and have no runs
or jobs until `bag reprocess` schedules the missing processors.

The GIN-indexed `search_vector` (ADR-0022) combines simple and German/English text
configurations over title and original filename (weight A), assigned tag names (B),
note and URL (C) and extracted text (D). Since `0005_search_fields` it is an ordinary
column, not a generated one, because tags live in other tables: triggers on `item`,
`item_tag` and `tag` recompute it in the transaction of every change, so application
code never writes it. A tag change on an item whose vector would exceed the tsvector
limit leaves the extracted text out of the vector instead of failing; other changes
that do not touch the extracted text behave the same way. Search matches the vector
against the OR of the query parsed in all three configurations. Listing pages by `id` in
descending order, relying on the `(owner_id, id)` unique index and the UUIDv7 time
ordering; `item_recent_idx` remains for future `created_at` ordering.

`item.search_head` (ADR-0025, `0006_search_partial`) is a second tsvector with the A, B
and C lexemes of `search_vector` (title and filename, tags, note and URL) and no extracted
text, with its own GIN index `item_search_head_idx`. The same trigger functions write it
in the same statement as `search_vector`; it is never written by application code and is
not exported. `item.search_names` (ADR-0026, `0007_search_followups`) is text with one line
pair per name of the item (filename, title, each tag): the lowercased, accent-folded name and
its folded `ä ö ü ß` transliteration (`bag_name_key`). The same triggers write it; it is not
exported. `item_names_trgm_idx` is a `pg_trgm` GIN index over it and replaced
`item_filename_trgm_idx`. Since `0007` the vectors also hold accent-free forms of title, note,
URL, filename and tag words, and the words of URL host and path; `search_vector` stores the
extracted text (D) before the other fields, which lets tag changes keep that part. Since
`0009_fold_text` the D part also holds the accent-free words of the extracted text
(`bag_body_vector`, ADR-0029). `bag_prefix_query` turns a parsed query into prefix operands
(typed words of at least two characters; exclusions stay exact).

`item.pinned_at` (ADR-0028, `0008_pinned`) is set while an item is on the Merkliste; pinning
again keeps the first time and unpinning clears it. The partial index `item_pinned_idx`
`(owner_id, pinned_at DESC, id DESC) WHERE pinned_at IS NOT NULL` serves the list. It is
exported and imported with the item; exports without it import as not pinned. The migration
only adds the column and the empty index (no rewrite); its downgrade drops both and every pin.

`relation_type = 'mentions'` (ADR-0046) is a directed relation from an item whose original
text or note holds `[[<id>|label]]` to the mentioned item, `created_by = 'user'`. The rows
are recomputed from text and note on capture and on each note edit; no migration was needed.

`item.remind_at` (ADR-0045, `0013_reminders`) is the Wiedervorlage: set, the item is due
once that time has passed; "Erledigt" clears it. The partial index `item_reminder_idx`
`(owner_id, remind_at, id) WHERE remind_at IS NOT NULL` serves the due and upcoming lists.
Export, import, trash, restore and purge treat it like `pinned_at`; exports without it
import without reminders.

Neutral links (ADR-0030, `0010_neutral_links`) are `relation` rows with
`relation_type = 'related_to'` and `created_by = 'user'`, stored once per unordered pair with the
smaller item id as `source_item_id`: `CHECK (relation_type <> 'related_to' OR source_item_id <
target_item_id)` turns the existing directional unique constraint into a per-pair one.
`CHECK (source_item_id <> target_item_id)` forbids self-links of every type; directional types
such as `duplicate_of` keep their direction. `relation_target_idx (owner_id, target_item_id,
relation_type)` serves lookups from the target side. The migration deleted imported self-links
and, of pairs stored both ways, all but the earliest row, then swapped reversed rows; its
downgrade keeps every row. Unlinking deletes the row; undo links again with a new
`created_at`. `bag import` skips self-links and swaps reversed pairs the same way.

Deletion is soft: `DELETE` sets `deleted_at` (kept on repeats), restore clears it,
and both bump `updated_at` only when the state changes. Detail routes hide rows
with `deleted_at` set; listings and search expose them with `trashed=true`. The
worker still processes jobs of trashed items, replays still resolve them, and
duplicate detection ignores them. Foreign keys do not cascade deletion: `bag purge`
removes jobs, runs, relations (either direction), tag and collection assignments
and blob rows before the item, after the retention period. Purged items are gone
for good, including their capture keys, so a later replay of that key creates a
new item. Physical objects outlive blob rows until `bag gc` finds no reference in
any owner's blob rows.

The export format (ADR-0014) serializes these tables per owner as JSONL with
string IDs and ISO 8601 timestamps; tag assignments keep `created_by` and
`confidence` so provenance survives a round trip.

`bag migrate` runs packaged migration assets, including in installed wheels.
Downgrades drop tables and are destructive; use only on disposable test databases.
Back up real data before migrations. Updating to `0002_jobs` or later requires running
`bag migrate` before starting the new API and worker, which otherwise report not ready.

`0005_search_fields` rewrites the search vector of every item in one transaction (it
holds a lock on `item` meanwhile; expect roughly 2–3 ms per typical item, more for very
large extracted texts), so run it with the API and worker stopped or idle. It needs no
extension and no new configuration. Its downgrade restores the generated column from
before and rewrites the table; tag and filename matching are lost again. The database
needs a UTF-8 locale that lower-cases non-ASCII letters (the `postgres:17` image does);
under a plain `C` locale umlaut handling in filenames and tags degrades.

`0006_search_partial` creates the `pg_trgm` extension (trusted since PostgreSQL 13; the
`postgres:17` image contains it and its default user owns the database), adds `search_head`,
backfills it for every item and builds two GIN indexes in one transaction. It rewrites
`item` (about 63 s for 30,000 items of 10 KB text on a slow shared core, plus the bloat of
a full-table update: run `VACUUM ANALYZE item` afterwards), so back up, stop or idle the API and worker, run `bag migrate`, then `VACUUM ANALYZE item`
and start the new containers (writes wait on the locks and captures fail retryably
meanwhile). `/ready` reports `not_ready` until it ran. The previous version of the code serves
its requests on the migrated schema but reports `not_ready` there (revision mismatch). The head adds about 3 % to the
size of the item vectors, 3.6 MB of index and 2.3 MB of trigram index at 30,000 items, and
about 0.35 ms to every item write and tag change. Its downgrade restores the trigger
functions of `0005`, drops the column, both indexes and the helper functions, and leaves
`pg_trgm` installed.

`0007_search_followups` creates the `unaccent` extension (trusted; shipped with `postgres:17`),
adds `search_names`, rebuilds `search_vector`, `search_head` and `search_names` of every item in
one transaction and swaps the trigram index (about 3.5 ms per item of 10 KB text; 1 min 47 s for
30,000 items on a development host). Same procedure as `0006`: back up, stop or idle API and
worker, `bag migrate`, `VACUUM ANALYZE item`, start the new containers. Its downgrade restores
the functions of `0006`, rebuilds every vector with them, drops `search_names` and its index,
recreates `item_filename_trgm_idx` and leaves `unaccent` installed.

`0009_fold_text` adds `bag_body_vector` and rebuilds `search_vector` of every item in one
transaction (the text vector costs about 2.7 times as much as before; ADR-0029). Same procedure
as `0007`. Its downgrade restores the text vectors of `0007` and rebuilds every vector.

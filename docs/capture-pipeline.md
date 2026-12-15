# Capture pipeline as built

JSON text/URL capture and multipart file capture are supported.

1. Limit the entire request body, including chunked input (default 1 MiB).
2. Resolve ownership using a hashed bearer token. Missing, invalid or revoked tokens receive 401.
3. Validate `content`, optional `kind: text`, `source` (default `api`), `user_note`,
   timezone-aware `captured_at` and UUID `client_capture_id`. Reject unknown fields,
   empty content, NUL and invalid Unicode. Preserve whitespace.
4. Reconcile the optional UUID `Idempotency-Key` header with the JSON key;
   conflicting values receive 422.
5. Lock the owner row inside the transaction and look up the capture key. Existing
   captures return their original ID, current processing status and duplicate
   relation without changing data.
6. For new captures, check live owner-scoped content hashes; insert the original,
   SHA-256 hash, any system duplicate relation, and one pending processing run plus
   one queued job per registered processor in one transaction.
7. Commit with `synchronous_commit=on` before returning or logging success. The
   response contains ID, `status: stored`, `processing_status: queued` and optional
   `duplicate_of`. Both initial capture and replay return HTTP 201.
8. `GET /api/v1/items/{id}` reads committed original text and, once processed,
   `extracted_text`. Unknown, foreign-owned and soft-deleted rows return 404.
   `GET /api/v1/items/{id}/processing` lists the runs of the item.

No fetching, extraction, language detection or AI runs on capture. `text/plain`
describes JSON text; it is not a trusted client file-MIME claim. Strings remain
untrusted and future clients must escape them before rendering.

Database/commit failure returns 503 without acknowledgement and schedules no jobs.
If the commit succeeds but the HTTP response is lost, retrying the same key returns
the saved item. Every retry-capable client should generate its key before the first
attempt. Without a key the client cannot distinguish a lost response from a failed
capture.

Integration tests inject a deferred commit failure and verify rollback, safe retry
and unchanged originals, along with concurrent replays and distinct same-content
captures. Oversize requests receive 413; validation errors receive 422 without
echoing private input. Transport timeouts belong at the reverse proxy. Page fetching,
garbage collection and search remain in `TODO.md`.

## URL capture

`POST /api/v1/capture/url` accepts `url` plus common source/note/time/retry fields
and optional `kind: url`. It validates absolute HTTP(S) syntax, rejects whitespace,
controls and backslashes, and limits URLs to 8192 characters. Validation returns
the original string without normalizing case, Unicode, port, escaping, query order
or fragment. Both `content` and `source_url` store that exact string.

No DNS, HTTP requests, redirects or blob writes occur during capture. Private
addresses are valid saved input; the worker's `url_fetch` processor enforces the
SSRF policy independently and skips them. MIME stays NULL until a page was fetched.
`ready` after capture-time processing means the capture is stored; whether the page
could be archived shows in the `url_fetch` run.

Capture locks the owner, resolves the shared text/URL/file idempotency key, hashes
the UTF-8 original and commits item/duplicate relation together. Replay preserves
the original even across routes. A new key with byte-identical input creates a
separate item with a duplicate relation. Equivalent URLs with different spellings
are not merged. Read the original through GET item; blob download is for files.

## File capture

`POST /api/v1/capture/file` accepts one `file` and an optional `metadata` JSON-string
form field. Metadata accepts `source`, `user_note`, timezone-aware `captured_at`,
`client_capture_id` and optional `kind: file`. Stored kind is derived from content.
The `Idempotency-Key` header works as for text; keys are unique across both routes.

The aggregate body is limited to `BAG_MAX_UPLOAD_BYTES + BAG_MAX_REQUEST_BYTES`;
the latter provides multipart/metadata overhead. The actual file is separately
limited to `BAG_MAX_UPLOAD_BYTES` (default 50 MiB), metadata to the JSON limit and
the multipart parser's 1 MiB part limit, whichever is lower. Empty files are valid.
Bodies spool to disk in bounded chunks. Authentication, metadata and file-size
validation complete before any permanent object write.

Under the owner capture lock, replay is resolved first. A new capture reads a
bounded signature prefix, ignores client MIME/extension, and copies the file in
64 KiB chunks into a unique storage temporary file while computing SHA-256. The
temporary file is flushed/fsynced, then hard-linked atomically to `ab/cd/<hash>`.
Existing objects must match hash and size; no object is overwritten. Directories
are fsynced before inserting item, blob, duplicate relation and jobs and committing.
Temporary upload paths never depend on the original filename.

Storage/commit failures cannot acknowledge a new capture. A failure after publication
may leave an unreferenced durable object; retry reuses it. Removing it immediately
would race other owners' captures, so orphans and crash-left `.upload-*` files are
only removed by the explicit `bag gc` command, which waits for the owner capture
locks and re-checks blob references before unlinking.

`GET /api/v1/items/{id}/content` scopes item and blob by owner, excludes trash and
checks the complete object's size and SHA-256 before sending any bytes. It returns
an attachment as `application/octet-stream`, with `nosniff`, CSP sandbox and private
no-store caching. The download filename removes path/control characters and is
percent-encoded; the item retains the original display name. The verified handle
is closed on success or disconnection. Missing/corrupt physical originals return
503; missing, foreign or trashed items return 404.

## Processing

After commit, `bag worker` claims the queued jobs, one per transaction, and runs
the processors with a lease. Each processor reads the item snapshot and, for files,
the integrity-verified original; it never rewrites `content`, the blob, the note or
the title. Per input:

- Text: `mime_detect` confirms `text/plain`; `text_extract` copies `content` to
  `extracted_text`, which feeds the search vector (weight D, ADR-0022).
- File: `mime_detect` re-derives `mime_type` and file kind from stored bytes;
  unknown signatures that are strict UTF-8 without NUL or control bytes become
  `text/plain`. `text_extract` decodes such text files up to 1 MiB (truncation is
  noted in `metadata`) and skips every other format. `pdf_text` extracts the text
  layer of PDFs (unparseable files fail permanently, encrypted ones are skipped)
  and recognises pages without a text layer by local OCR (ADR-0040), and
  `image_meta` records image dimensions. `ocr` recognises the words in PNG, JPEG,
  WebP and GIF images with Tesseract in a limited child process and stores them as
  `extracted_text`; without Tesseract it is `skipped` (`unavailable`). `thumbnail` renders
  PNG, JPEG, WebP and GIF originals into a re-encoded WebP `thumbnail` blob
  (ADR-0023): other formats and images over the limits are `skipped` with a
  reason in the run metadata, corrupt images fail permanently, and none of this
  changes the saved original or the capture response.
- URL: `mime_detect`, `text_extract` and `language` skip. `url_fetch` resolves the
  host, refuses non-public addresses, connects to the checked address, follows at
  most five re-checked redirects and reads up to `BAG_FETCH_MAX_BYTES`. The body
  becomes a `snapshot` blob; HTML and plain text fill `extracted_text` and, if the
  item has no title yet, `title`. For HTML it also builds an `archive` blob with
  the page's images, styles and fonts inlined and active content removed (ADR-0043).
  Refused or disabled fetches are `skipped` with a
  reason in `metadata.url_fetch`; HTTP errors, oversize bodies and loops fail.
  Later, the link watcher (ADR-0041) fetches saved links again about monthly and
  records `gone`, `unreachable` or `changed` in `metadata.link_check`, never touching
  the snapshot or text.
- Mail (ADR-0044): the worker stores allowed messages from an IMAP folder as file
  items; `mime_detect` recognises `message/rfc822`, `text_extract` skips it and
  `mail_text` writes envelope and body to `extracted_text`, the subject as default
  title, and an HTML body as the sandboxed `snapshot`. Attachments are captured as
  file items of their own and linked to the mail.
- Imports from other apps (`bag import --from`, ADR-0042) use these same capture
  paths with `source = import:<format>`, the original date as `captured_at` and a
  derived client capture ID.
- Language: for the same plain text, `language` sets `de` or `en` from function-word
  counts when the evidence is clear, so German and English stemming apply in the
  search vector; short, mixed or non-text items keep the `simple` configuration.

Retryable failures such as an unavailable or corrupt original requeue with backoff
up to `BAG_JOB_MAX_ATTEMPTS`; the run then shows `failed` with a bounded, generic
message while the original stays intact and downloadable. The item status follows
the runs: `queued`, `processing`, `ready`, `partial` or `failed`. A crashed worker
leaves an expired lease that another worker reclaims; results of a lost lease are
discarded. Clients poll `GET /api/v1/items/{id}` or `/processing` for progress.
`POST /api/v1/items/{id}/reprocess` schedules every processor again after a
permanent failure or a new processor; `bag reprocess` covers whole bags.

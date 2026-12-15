# ADR-0044: E-mail to the Bag

**Status:** accepted
**Date:** 2026-12-15

## Context

Vision C-05 (issue #48): invoices, booking confirmations and tickets arrive by mail, and
forwarding is a gesture everyone already knows. A forwarded mail should become an item
with its original kept, and its attachments items of their own, linked to it. Running an
SMTP server would expose a new public service; reading a mailbox does not.

## Decision

- **IMAP pull, no SMTP:** the worker reads one IMAP folder (`BAG_MAIL_IMAP_FOLDER`,
  default `Bag`) every `BAG_MAIL_POLL_MINUTES` (5); `bag mail-fetch` reads it once.
  Only TLS: implicit TLS on 993 (default) or STARTTLS, certificates always verified;
  plain IMAP is not offered. The password is a setting (`BAG_MAIL_IMAP_PASSWORD`, best an
  app password for this mailbox only) and is never logged. The owner points a forwarding
  address or a server-side filter rule at that folder.
- **Allowlist:** nothing is read until `BAG_MAIL_ALLOWED_SENDERS` names at least one
  address. Only messages whose `From` address is on the list are stored; others are
  marked seen and counted as `rejected`. `From` can be forged, so the folder should be
  fed only by the owner's own forwarding or filter rule; the worst a forged mail can do is
  add an item.
- **What is stored:** the raw message as the original (`<subject>.eml`, MIME
  `message/rfc822`, `source = mail`, the `Date` header as `captured_at`). Each attachment,
  and each mail forwarded as an attachment, becomes a file item of its own (same source and
  date), linked to the mail (ADR-0030). Images embedded in the HTML (`cid:`) stay part of
  the mail. Size limits: `BAG_MAIL_MAX_BYTES` (25 MiB) per message, `BAG_MAX_UPLOAD_BYTES`
  per attachment; larger ones are counted as `too_large` and left out.
- **Processing:** `sniff_mime` recognises a message by its header block. A new processor
  `mail_text` parses the stored `.eml` with Python's `email` package and writes sender,
  recipients, subject, attachment names and the body (plain text, else the HTML as text) to
  `extracted_text`, the subject as default title, the language, and the envelope to
  `metadata.mail_text`. An HTML body is stored as the derived `snapshot` and shown only in
  the sandboxed preview, where the preview policy blocks remote images (and so tracking
  pixels) and scripts.
- **Exactly once:** messages are fetched with `BODY.PEEK[]` and marked `\Seen` only
  after the item is committed. The client capture ID is a UUIDv5 of the `Message-ID` (or
  of the raw bytes), attachments add their index and hash, so a crash and a repeat create
  nothing twice. Log lines carry counts only, never addresses or subjects.
- **Found again:** `art:mail` (`email`, `e-mail`) filters mail items; the item detail
  shows sender, recipients, subject, date and attachments, the HTML view and the original
  download.

## Consequences

- Mail stays in the mailbox (marked seen); deleting it there is the owner's choice.
- Mail from senders not on the list is silently skipped; the counts of each run show it.
- No reply, no sending, no SMTP: the Bag never writes mail.
- Very large mailboxes are read 50 messages per run (`BAG_MAIL_BATCH`).

# ADR-0039: PDF hits name their page

**Status:** accepted
**Date:** 2026-12-15

## Context

Vision F-06 (issue #41): a hit in a long PDF should say on which page the words are, show
the snippet from that page, and open that page. The extracted text of a PDF was one cleaned
string; where a page began was lost. Originals are always served as sandboxed attachments
(ADR-0005); a PDF is never rendered inline by the Bag.

## Decision

- **Offsets, not rows:** `pdf_text` cleans each page on its own, joins the pages with one
  newline and records `page_starts`, the character offset of every page in
  `extracted_text`, in `item.metadata.pdf_text`. No new table and no migration: the offsets
  travel with the item through export and import, and the extracted text stays exactly
  what search indexes. Items extracted before this change have no offsets and carry no page
  until `bag reprocess`.
- **Search:** for the hits of the returned page that are PDFs and matched in their text,
  one extra statement cuts the pages from the text, finds the first page whose own text
  vector holds a query word (the same `bag_body_vector` the index uses) and builds the
  snippet from that page. The result carries `page`, from 1; other hits carry `null`.
  Damaged or missing offsets are ignored, never an error.
- **Viewing a page:** `GET /api/v1/items/{id}/pages/{n}` returns the text of page `n`, the
  page count and how many pages have text. The web UI links a hit to
  `#/items/<id>?seite=n&q=…`, which shows that page's text with the query words marked and
  links to the neighbouring pages. The original stays a download: rendering the PDF itself
  in the browser would need serving untrusted PDFs inline, which ADR-0005 rules out for now.

## Consequences

- The page is that of the text layer; scanned pages without text (P-04, OCR) have none.
- A truncated extraction (5 MB, 2000 pages) has offsets only for the pages it kept; the
  page view says how many.
- Finding the page parses the text of a few hits again, like the snippet already does; it
  runs only for hits that matched in the text.

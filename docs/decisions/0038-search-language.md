# ADR-0038: A small search language, facets and saved searches

**Status:** accepted
**Date:** 2026-12-15

## Context

Vision F-01, F-08 and F-02 (issue #42) ask for filters typed into the search box, facets
that show how the hits divide, and saved searches. The search already has filter
parameters (ADR-0019) and web-search operators (quotes, `OR`, `-`), which must keep
working. Questions to settle: which syntax, what happens to input that looks like a filter
but is not one, how dates are read, and where facets and saved searches live.

## Decision

- **Syntax:** words of the form `key:value` with German and English keys (`art`/`kind`,
  `tag`, `sammlung`/`collection`, `site`, `vor`/`before`, `nach`/`after`, `jahr`/`year`,
  `ist`/`is`, `hat`/`has`). A leading `-` negates; a value in double quotes may contain
  spaces. Parsing (`bag.query`) is a total function: a key or value that is not understood
  leaves the word as text, unchanged, so `https://a.b/c:d`, `12:30` or `farbe:rot` are
  searched and never refused. At most 20 filters are taken; the rest stays text.
- **Meaning:** filters are SQL conditions on the item, values always bound as parameters.
  `art:pdf` means the MIME type, the other kinds the item kind. `site:` compares the host
  of `source_url` without `www.`, the host itself or any subdomain. Tag and collection
  names compare without case. They combine with AND with the existing query parameters.
- **Dates:** `YYYY`, `YYYY-MM` or `YYYY-MM-DD` name a period; `nach:` is from its start,
  `vor:` before its start, `jahr:` within it. Periods are read in the IANA zone of the
  `tz` parameter (the web UI sends the browser's); an unknown zone means UTC. The capture
  time stays stored in UTC.
- **Filters only:** a query without words lists the matches newest first with rank 0, so
  `ist:gemerkt art:pdf` is a useful search of its own.
- **Echo:** the search response carries `text` and `filters` (name, value, negation, the
  words as typed), so the UI shows recognised filters as chips and removes one by deleting
  its words from the query. The query in the URL stays the single source of truth.
- **Facets:** `GET /api/v1/search/facets` counts the newest 5000 hits (whole-word and
  partial, the same conditions as the search) by kind (plus PDF), year in the given zone,
  top ten tags and top ten sites, and returns for each the word that narrows to it. A
  separate request keeps the search itself as fast as before. `capped` says when the limit
  was reached.
- **Saved searches:** a table `saved_search` (owner, unique name, query text; migration
  0012) with list, create, rename/change and delete under `/api/v1/searches`. A saved
  search stores the query text, not its result or parsed form, so it follows later
  improvements of the search. Token scopes apply as for every route (read to list, write
  to change). The export writes `saved_searches.jsonl`; imports of older exports without
  that file still work, and an invalid entry aborts the import before anything is written.

## Consequences

- Searching for a literal `art:pdf` needs quotes (`"art:pdf"`), which is the usual
  convention of search engines.
- The golden queries (F-09) run unchanged; none of them contains a filter word, and the
  parser leaves them untouched.
- Facet counts are exact up to 5000 hits and say so beyond; a larger collection may later
  need counting in SQL instead of the API process.
- Saved searches are per user, not shared, as everything else in the Bag.

# ADR-0031: Local link metadata and field provenance

**Status:** accepted
**Date:** 2026-12-15

## Context

Spec Phase 3D (Gate D) asks for useful link cards from permitted Open Graph, canonical and
JSON-LD hints, without weakening the SSRF, size, redirect and time limits of URL fetching, and
without external providers. Missing or malformed metadata must never stop a URL from being saved.
It also asks for per-field source, time and confidence, explicit user overrides including
deliberately cleared values, and that reprocessing never restores a title the user rejected or
blanked. Until now `url_fetch` took only the HTML `<title>` and wrote it as a NULL-only default:
clearing a title and reprocessing brought it back.

## Decision

**Parsing.** `bag.pagemeta` reads the page `url_fetch` has already downloaded, so no request is
added and every existing limit stays. It collects `og:*` and `twitter:*` meta tags,
`<meta name="description|author|application-name">`, `article:published_time`,
`<link rel="canonical">`, the `<title>` and up to 10 JSON-LD blocks (256 KiB in total, nesting
depth 4). For each field the first hint present wins, in this order:

| Field | Preference |
|---|---|
| title | `og:title`, JSON-LD, `twitter:title`, `<title>` |
| description | `og:description`, JSON-LD, `twitter:description`, meta description |
| site_name | `og:site_name`, JSON-LD (`publisher`, else the `WebSite` node), `application-name` |
| page_type | `og:type`, JSON-LD `@type` |
| canonical_url | `<link rel="canonical">`, `og:url`, JSON-LD `url` |
| author, published | JSON-LD, then meta author / `article:published_time` |

In JSON-LD the page's own entity (Article, Recipe, Product, …) is used; `WebSite`,
`Organization`, `BreadcrumbList` and similar site nodes only name the site. Values are cleaned
plain text, at most 300 characters (descriptions 1,000); URLs must be absolute http(s) without
credentials. Image URLs (`og:image`) are not kept, so nothing can load them later. Broken JSON,
markup or values just mean fewer fields. The result, with the hint each field came from, is
stored as `item.metadata.url_fetch.page`; the item's original URL is never changed.

**Provenance.** `item.metadata.fields.<column>` records who set an item field:
`{"source": "user", "at": …, "cleared": true|false}` for a user edit, or
`{"source": "url_fetch", "origin": "og:title", "at": …}` when a processor filled it. A processor
default is written only into an empty column whose source is not `user`, in the same statement
that records its source. `PATCH` with `title` (a value or `null`) marks the title as the user's,
so neither a cleared nor a changed title is ever filled again. Confidence is not recorded: the
parsed hints are the page's own statements, not estimates; the column stays reserved for later
AI suggestions.

**API and UI.** Item detail carries `link` (the page hints with `origins` and `fetched_at`, for
`url` items) and `field_sources`. Summaries carry `link_description` (at most 300 characters)
and `link_site`. The feed shows the description below a link's title and the site name (or the
host) in its meta line; a content hit in a link is named "Seitentext". The item view gets a
"Seite" card (site, description, author, date, a different canonical address as a plain link)
and says under the title field where the title came from: "Aus der gespeicherten Seite (Open
Graph)", "Von dir gesetzt" or "Von dir geleert".

## Consequences

Link cards come from the snapshot alone and work offline from external services. Existing links
get their card after `POST /items/{id}/reprocess`, or all at once with
`bag reprocess --kind url --scope all`; titles that users edited before this change
carry no `user` marker yet, so a title that was cleared earlier can still be filled once on
reprocessing. A user cannot hand a title back to automation except by setting it again; a
"reset to page title" action would be a follow-up. The description is shown but not searchable;
indexing it would need a search-vector migration. The same `PATCH` fix makes a chosen language
stick on items whose language was never detected (`jsonb_set` could not create the marker).

# ADR-0029: Accent folding of the extracted text

**Status:** accepted (amends ADR-0026)
**Date:** 2026-12-14

## Context

ADR-0026 folded accents in titles, names, tags, notes, URLs and the query, but not in the
extracted text, to avoid a second parse of every document. The device test of 2026-11-21 (check
l12) showed the cost of that gap: a saved text "Café am Wochenmarkt" was not found by `cafe`.
For a text item the typed text *is* the extracted text, so the most common way to save a few
words could not be found without typing the accent.

## Decision

Migration `0009_fold_text` builds the text part (weight D) of `search_vector` with
`bag_body_vector`, which is `bag_field_vector(body, config, 'D')`: the written words as before,
plus the accent-free words that differ from them. Only new lexemes are added, so term
frequencies and the ranking of unaccented text stay the same. The folded words carry weight D,
so a tag change keeps them with the stored text part (`bag_refresh_item_search`), and the match
reason stays "content". The migration rebuilds `search_vector` of every item in one transaction;
`search_head` and `search_names` are unchanged. An item whose vector no longer fits keeps
everything but its text part, as before.

## Consequences

`cafe` finds a saved text, a page snapshot or a PDF that says `Café`, `brulee` finds
`brûlée`. Measured on a development host with 500 German texts of 16.6 KB, rich in umlauts: the
text vector costs 5.6 ms instead of 2.1 ms per document and is about 4 % larger. That cost falls
on the worker and the migration, never on capture or search. The snippet does not mark a word
that was only found folded (`ts_headline` parses the original text); the match reason still
names the content.

Still not covered: substrings and compound parts in the extracted text, and the German
transliteration (`mueller` for `Müller`) in it. Words folded by `unaccent` lose umlauts
(`müller` → `muller`), so `muller` finds `Müller` in the text, but `mueller` does not.

Upgrade: back up, stop or idle API and worker, `bag migrate`, `VACUUM ANALYZE item`, start the
new containers. The downgrade restores the text vectors of 0007 and rebuilds every vector.

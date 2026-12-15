# Search quality: golden queries (vision F-09)

`tests/test_search_quality.py` captures the invented items of `corpus.json` through the API,
lets the worker process them (PDF text, language), then runs every query of `queries.json`
and measures, over the first ten results:

- **Recall@10**: the share of a query's relevant items among the first ten,
- **MRR**: the mean of 1 / rank of the first relevant item (0 when none is found).

`baseline.json` holds both totals and, per query, the recall and the rank of the first
relevant hit. The test fails as soon as one query loses a relevant hit or finds it lower,
so every ranking change is a deliberate decision. Improvements pass and are printed. In
GitHub Actions the full table goes to the job summary.

```sh
# after an intended change: run, read the differences, then record the new baseline
BAG_SEARCH_BASELINE_UPDATE=1 uv run pytest tests/test_search_quality.py
git diff tests/search_quality/baseline.json
```

**Adding a query:** describe what a person would type, list the keys that must be found and
say in `why` which search feature it exercises. Keep the data invented: no real names,
addresses, account or document numbers. Distractor items (`distractor-*`) mention a query
word many times in their body; a title or file name hit must still come first.

**Known misses** (recall 0 in the baseline, kept on purpose so an improvement shows):
compound parts inside body text (`Lissabon hotel` → "Hotelbuchung", `Geschenk Mama` →
"Geschenkideen", `Nebenkosten` → "Nebenkostenabrechnung"), `tuev` for "TÜV", and typos
(`rechnug`).

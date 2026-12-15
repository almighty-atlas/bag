"""Search quality on golden queries (vision F-09, tests/search_quality/README.md).

Seeds an invented corpus through the API, runs every golden query and measures Recall@10 and
the reciprocal rank of the first relevant hit. The result is compared with baseline.json: any
query that loses a relevant hit or finds it lower fails the test, so a ranking change is
always a visible, deliberate decision. Improvements pass and are reported; record them with
BAG_SEARCH_BASELINE_UPDATE=1. In CI the report is also written to the job summary.
"""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from bag.config import Settings
from bag.search import search_items
from bag.storage import FileSystemStorage
from bag.worker import Worker
from fastapi.testclient import TestClient
from helpers import PNG, build_pdf, drain

pytestmark = pytest.mark.integration

HERE = Path(__file__).parent / "search_quality"
TOP = 10


def load(name: str) -> Any:
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def seed(client: TestClient, headers: dict[str, str], settings: Settings) -> dict[str, str]:
    """Captures every corpus item like a client would; returns item ID → key."""
    keys: dict[str, str] = {}
    for item in load("corpus.json")["items"]:
        note = item.get("note")
        if item["kind"] == "text":
            response = client.post(
                "/api/v1/capture/text",
                json={"content": item["text"], "user_note": note},
                headers=headers,
            )
        elif item["kind"] == "url":
            response = client.post(
                "/api/v1/capture/url", json={"url": item["url"], "user_note": note}, headers=headers
            )
        else:
            body, mime = (
                (PNG, "image/png")
                if item.get("png")
                else (build_pdf(item["pdf_text"]), "application/pdf")
            )
            response = client.post(
                "/api/v1/capture/file",
                files={"file": (item["filename"], body, mime)},
                data={"metadata": json.dumps({"user_note": note})},
                headers=headers,
            )
        assert response.status_code == 201, response.text
        item_id = response.json()["id"]
        keys[item_id] = item["key"]
        changes = {name: item[name] for name in ("title", "tags", "collections") if name in item}
        if changes:
            patched = client.patch(f"/api/v1/items/{item_id}", json=changes, headers=headers)
            assert patched.status_code == 200, patched.text
    # Several processors per item: room for all of them.
    drain(Worker(settings, FileSystemStorage(settings.storage_path)), limit=1000)
    return keys


def measure(settings: Settings, owner_id: Any, keys: dict[str, str]) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    for query in load("queries.json")["queries"]:
        page = search_items(settings, owner_id, q=query["q"], limit=TOP, offset=0)
        found = [keys.get(str(row.id), "?") for row in page.results]
        relevant = set(query["relevant"])
        ranks = [index + 1 for index, key in enumerate(found) if key in relevant]
        results[query["q"]] = {
            "recall": round(len(relevant.intersection(found)) / len(relevant), 4),
            "first": ranks[0] if ranks else None,
            "found": found,
            "why": query["why"],
        }
    return results


def summary(results: dict[str, dict[str, Any]]) -> dict[str, float]:
    count = len(results)
    return {
        "recall_at_10": round(sum(r["recall"] for r in results.values()) / count, 4),
        "mrr": round(sum(1 / r["first"] for r in results.values() if r["first"]) / count, 4),
    }


def compare(
    results: dict[str, dict[str, Any]], baseline: dict[str, Any]
) -> tuple[list[str], list[str]]:
    """Per query: worse (lost recall or lower first hit) and better than the baseline."""
    worse, better = [], []
    for q, now in results.items():
        before = baseline["queries"].get(q)
        if before is None:
            better.append(f"{q!r}: new query (recall {now['recall']}, first hit {now['first']})")
            continue
        old_first = before["first"] or TOP + 1
        new_first = now["first"] or TOP + 1
        line = (
            f"{q!r}: recall {before['recall']} → {now['recall']}, "
            f"first hit {before['first']} → {now['first']} ({now['why']}); found {now['found']}"
        )
        if now["recall"] < before["recall"] or new_first > old_first:
            worse.append(line)
        elif now["recall"] > before["recall"] or new_first < old_first:
            better.append(line)
    return worse, better


def report(
    results: dict[str, dict[str, Any]], totals: dict[str, float], base: dict[str, Any]
) -> str:
    lines = [
        "## Search quality (golden queries)",
        "",
        f"Recall@10 **{totals['recall_at_10']}** (baseline {base.get('recall_at_10')}), "
        f"MRR **{totals['mrr']}** (baseline {base.get('mrr')}), {len(results)} queries.",
        "",
        "| Query | Recall@10 | First hit | Tests |",
        "| --- | --- | --- | --- |",
    ]
    for q, r in results.items():
        lines.append(f"| `{q}` | {r['recall']} | {r['first'] or '–'} | {r['why']} |")
    return "\n".join(lines) + "\n"


def test_golden_queries_do_not_get_worse(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    owner = client.get("/api/v1/session", headers=headers).json()["owner_id"]
    results = measure(settings, owner, seed(client, headers, settings))
    totals = summary(results)
    baseline_path = HERE / "baseline.json"
    if os.environ.get("BAG_SEARCH_BASELINE_UPDATE") == "1":
        stored = {
            **totals,
            "queries": {
                q: {"recall": r["recall"], "first": r["first"]} for q, r in results.items()
            },
        }
        baseline_path.write_text(
            json.dumps(stored, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    text = report(results, totals, baseline)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(text)
    worse, better = compare(results, baseline)
    if better:
        print("Better than the baseline (record with BAG_SEARCH_BASELINE_UPDATE=1):")
        print("\n".join(better))
    assert not worse, "Search got worse for:\n" + "\n".join(worse)
    assert totals["recall_at_10"] >= baseline["recall_at_10"]
    assert totals["mrr"] >= baseline["mrr"]

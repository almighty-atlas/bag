"""Timeline and "on this day": vision F-03."""

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from bag.config import Settings
from fastapi.testclient import TestClient
from test_search_fields import add_user, found, text

pytestmark = pytest.mark.integration


def get(client: TestClient, headers: dict[str, str], path: str, **params: Any) -> Any:
    response = client.get(path, params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_days_are_counted_per_local_day(client: TestClient, headers: dict[str, str]) -> None:
    text(client, headers, "a", captured_at="2025-03-14T09:00:00Z")
    text(client, headers, "b", captured_at="2025-03-14T20:00:00Z")
    # 23:30 UTC on 14 March is already 15 March in Berlin.
    text(client, headers, "c", captured_at="2025-03-14T23:30:00Z")
    text(client, headers, "d", captured_at="2024-12-31T23:30:00Z")
    gone = text(client, headers, "e", captured_at="2025-06-01T12:00:00Z")
    client.delete(f"/api/v1/items/{gone}", headers=headers)

    utc = get(client, headers, "/api/v1/timeline", year=2025)
    assert utc["time_zone"] == "UTC"
    assert utc["days"] == [{"date": "2025-03-14", "count": 3}]
    berlin = get(client, headers, "/api/v1/timeline", year=2025, tz="Europe/Berlin")
    assert berlin["days"] == [
        {"date": "2025-01-01", "count": 1},
        {"date": "2025-03-14", "count": 2},
        {"date": "2025-03-15", "count": 1},
    ]
    assert berlin["years"] == [{"year": 2025, "count": 4}]
    assert {row["year"]: row["count"] for row in utc["years"]} == {2024: 1, 2025: 3}
    # The default year is the current one; an unknown zone means UTC.
    current = get(client, headers, "/api/v1/timeline", tz="Mars/Olympus")
    assert current["year"] == datetime.now(UTC).year and current["time_zone"] == "UTC"
    for bad in ({"year": 1800}, {"year": "x"}, {"tz": "../etc"}):
        assert client.get("/api/v1/timeline", params=bad, headers=headers).status_code == 422


def test_a_day_opens_as_a_query(client: TestClient, headers: dict[str, str]) -> None:
    first = text(client, headers, "a", captured_at="2025-03-14T09:00:00Z")
    second = text(client, headers, "b", captured_at="2025-03-14T23:30:00Z")
    text(client, headers, "c", captured_at="2025-03-16T09:00:00Z")
    assert found(client, headers, "am:2025-03-14") == [second, first]
    assert found(client, headers, "am:2025-03-14", tz="Europe/Berlin") == [first]


def test_on_this_day_lists_earlier_years(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    zone = ZoneInfo("Europe/Berlin")
    now = datetime.now(zone)
    if (now.month, now.day) == (2, 29):
        pytest.skip("no earlier 29 February one and two years ago")
    noon = now.replace(hour=12, minute=0, second=0, microsecond=0)
    last_year = [
        text(
            client,
            headers,
            f"v{n}",
            captured_at=(noon.replace(year=now.year - 1) + timedelta(minutes=n)).isoformat(),
        )
        for n in range(7)
    ]
    older = text(client, headers, "alt", captured_at=noon.replace(year=now.year - 3).isoformat())
    text(client, headers, "heute", captured_at=noon.isoformat())
    text(
        client,
        headers,
        "gestern vor einem Jahr",
        captured_at=(noon.replace(year=now.year - 1) - timedelta(days=1)).isoformat(),
    )
    result = get(client, headers, "/api/v1/timeline/on-this-day", tz="Europe/Berlin")
    assert result["date"] == now.date().isoformat()
    assert [year["year"] for year in result["years"]] == [now.year - 1, now.year - 3]
    first = result["years"][0]
    assert first["date"] == noon.replace(year=now.year - 1).date().isoformat()
    assert [item["id"] for item in first["items"]] == last_year[::-1][:5]
    assert first["more"] is True
    assert [item["id"] for item in result["years"][1]["items"]] == [older]
    assert result["years"][1]["more"] is False
    other = add_user(settings, "fremd")
    assert get(client, other, "/api/v1/timeline/on-this-day")["years"] == []
    assert get(client, other, "/api/v1/timeline")["years"] == []

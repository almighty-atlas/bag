"""The iOS Shortcut "In die Tasche" (vision C-08, clients/ios-shortcut/README.md).

The Shortcut cannot run here, so this test sends exactly the requests the guide builds:
the same paths, headers, bodies and the digits-only Idempotency-Key it assembles from
random numbers, with a capture-only token (ADR-0034).
"""

import random
from typing import Any

from bag.config import Settings
from bag.db import connection
from bag.tokens import create_token
from fastapi.testclient import TestClient
from helpers import PNG

SOURCE = "ios-shortcut"


def shortcut_key(rng: random.Random) -> str:
    """The guide's key: random numbers joined into the 8-4-4-4-12 shape, version nibble 4."""
    return (
        f"{rng.randint(10_000_000, 99_999_999)}-{rng.randint(1000, 9999)}"
        f"-4{rng.randint(100, 999)}-8{rng.randint(100, 999)}"
        f"-{rng.randint(100_000, 999_999)}{rng.randint(100_000, 999_999)}"
    )


def shortcut_headers(settings: Settings, key: str) -> dict[str, str]:
    _, secret = create_token(settings, "iPhone", scopes=("capture",))
    return {"Authorization": f"Bearer {secret.get_secret_value()}", "Idempotency-Key": key}


def stored(settings: Settings, item_id: str) -> dict[str, Any]:
    with connection(settings) as conn:
        row = conn.execute(
            "SELECT kind, source, content, source_url, user_note FROM item WHERE id = %s",
            (item_id,),
        ).fetchone()
    assert row is not None
    return dict(row)


def test_shortcut_text_url_and_file_requests(
    settings: Settings, client: TestClient, token: str
) -> None:
    rng = random.Random(35)
    text_key, url_key, file_key = (shortcut_key(rng) for _ in range(3))

    # Text: the shared selection, the clipboard or dictation, plus an optional note.
    text = client.post(
        "/api/v1/capture/text",
        json={"content": "Idee unterwegs\nzweite Zeile", "source": SOURCE, "user_note": "Bus"},
        headers=shortcut_headers(settings, text_key),
    )
    assert text.status_code == 201, text.text
    assert set(text.json()) >= {"id", "status"}
    assert stored(settings, text.json()["id"]) == {
        "kind": "text",
        "source": SOURCE,
        "content": "Idee unterwegs\nzweite Zeile",
        "source_url": None,
        "user_note": "Bus",
    }

    # URL: a Safari page or any shared link.
    url = client.post(
        "/api/v1/capture/url",
        json={"url": "https://example.org/artikel?x=1", "source": SOURCE},
        headers=shortcut_headers(settings, url_key),
    )
    assert url.status_code == 201, url.text
    assert stored(settings, url.json()["id"])["kind"] == "url"

    # File: the guide's form body, a file field and a metadata text field.
    file = client.post(
        "/api/v1/capture/file",
        files={"file": ("IMG_0001.png", PNG, "image/png")},
        data={"metadata": '{"source":"ios-shortcut"}'},
        headers=shortcut_headers(settings, file_key),
    )
    assert file.status_code == 201, file.text
    assert stored(settings, file.json()["id"])["source"] == SOURCE


def test_shortcut_retry_with_the_same_key_stores_once(
    settings: Settings, client: TestClient, token: str
) -> None:
    headers = shortcut_headers(settings, shortcut_key(random.Random(8)))
    body = {"content": "nur einmal", "source": SOURCE}
    first = client.post("/api/v1/capture/text", json=body, headers=headers)
    again = client.post("/api/v1/capture/text", json=body, headers=headers)
    assert first.status_code == again.status_code == 201
    assert again.json()["id"] == first.json()["id"]
    with connection(settings) as conn:
        count = conn.execute(
            "SELECT count(*) AS n FROM item WHERE content = 'nur einmal'"
        ).fetchone()
    assert count == {"n": 1}


def test_shortcut_token_cannot_read_back(
    settings: Settings, client: TestClient, token: str
) -> None:
    headers = shortcut_headers(settings, shortcut_key(random.Random(1)))
    saved = client.post(
        "/api/v1/capture/text", json={"content": "geheim", "source": SOURCE}, headers=headers
    )
    assert saved.status_code == 201
    for path in ("/api/v1/items", f"/api/v1/items/{saved.json()['id']}", "/api/v1/search?q=x"):
        assert client.get(path, headers=headers).status_code == 403
    # Who-am-I still works, so the Shortcut guide can test the token.
    session = client.get("/api/v1/session", headers=headers).json()
    assert session["scopes"] == ["capture"]

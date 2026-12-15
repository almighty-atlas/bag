"""Token scopes and expiry (ADR-0034, vision S-02)."""

import json
import re
from datetime import UTC, datetime, timedelta

import pytest
from bag.api import create_app, required_scope
from bag.cli import main
from bag.config import Settings
from bag.db import connection
from bag.ids import uuid7
from bag.sessions import set_password
from bag.tokens import TokenAdminError, create_token
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from helpers import PNG
from pydantic import SecretStr

PASSWORD = "correct horse battery staple"
CSRF = {"X-Bag-Csrf": "1"}
ALL = ("capture", "read", "write")


def bearer(settings: Settings, *scopes: str, expires: datetime | None = None) -> dict[str, str]:
    _, secret = create_token(settings, "t", scopes=scopes, expires_at=expires)
    return {"Authorization": f"Bearer {secret.get_secret_value()}"}


def protected_routes() -> list[tuple[str, str]]:
    """Every method and path of the API that a token may call, from the app itself."""
    app = create_app(Settings(database_url=SecretStr("postgresql://x:y@127.0.0.1:1/z_test")))
    routes = []
    for route in app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith("/api/"):
            continue
        for method in sorted(route.methods or ()):
            if (method, route.path) == ("POST", "/api/v1/session"):
                continue  # the login itself
            routes.append((method, route.path))
    return routes


def concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", lambda _: str(uuid7()), path)


def test_required_scope_rules() -> None:
    assert required_scope("POST", "/api/v1/capture/file") == "capture"
    assert required_scope("GET", "/api/v1/items/x/content") == "read"
    assert required_scope("HEAD", "/api/v1/items") == "read"
    assert required_scope("PATCH", "/api/v1/items/x") == "write"
    assert required_scope("POST", "/api/v1/items/x/restore") == "write"
    assert required_scope("GET", "/api/v1/session") is None
    # Every route of the app falls under one of the three scopes or is who-am-I.
    assert len(protected_routes()) > 30


def test_every_route_refuses_tokens_without_its_scope(
    settings: Settings, client: TestClient, token: str
) -> None:
    lacking = {scope: bearer(settings, *(s for s in ALL if s != scope)) for scope in ALL}
    for method, path in protected_routes():
        url = concrete(path)
        anonymous = client.request(method, url)
        assert anonymous.status_code in (401, 403), (method, path, anonymous.status_code)
        needed = required_scope(method, path)
        if needed is None:
            continue
        response = client.request(method, url, headers=lacking[needed])
        if path.startswith("/api/v1/tokens") or (method, path) == ("DELETE", "/api/v1/session"):
            # Session-only routes refuse every token, whatever its scopes.
            assert response.status_code == 403, (method, path)
            continue
        assert response.status_code == 403, (method, path, response.status_code)
        assert needed in response.json()["detail"]


def test_capture_only_token_saves_but_reads_nothing(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    capture = bearer(settings, "capture")
    saved = client.post("/api/v1/capture/text", json={"content": "Idee"}, headers=capture)
    assert saved.status_code == 201
    item = saved.json()["id"]
    image = client.post(
        "/api/v1/capture/file", files={"file": ("a.png", PNG)}, headers=capture
    ).json()["id"]
    url = client.post("/api/v1/capture/url", json={"url": "https://example.org/"}, headers=capture)
    assert url.status_code == 201
    # Repeating a capture with the same key answers with the same ID, nothing more.
    key = {**capture, "Idempotency-Key": str(uuid7())}
    first = client.post("/api/v1/capture/text", json={"content": "x"}, headers=key).json()
    again = client.post("/api/v1/capture/text", json={"content": "x"}, headers=key).json()
    assert first == again and set(first) == {"id", "status", "processing_status", "duplicate_of"}
    for path in (
        "/api/v1/items",
        f"/api/v1/items/{item}",
        f"/api/v1/items/{image}/content",
        f"/api/v1/items/{image}/thumbnail",
        "/api/v1/search?q=Idee",
        "/api/v1/tags",
    ):
        assert client.get(path, headers=capture).status_code == 403, path
    assert client.delete(f"/api/v1/items/{item}", headers=capture).status_code == 403
    me = client.get("/api/v1/session", headers=capture).json()
    assert me["via"] == "token" and me["scopes"] == ["capture"]
    # The full token still sees everything the capture token saved.
    assert client.get(f"/api/v1/items/{item}", headers=headers).status_code == 200


def test_read_and_write_tokens(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    item = client.post("/api/v1/capture/text", json={"content": "lesen"}, headers=headers).json()
    read = bearer(settings, "read")
    assert client.get(f"/api/v1/items/{item['id']}", headers=read).status_code == 200
    assert (
        client.post("/api/v1/capture/text", json={"content": "x"}, headers=read).status_code == 403
    )
    patch = {"title": "neu"}
    assert client.patch(f"/api/v1/items/{item['id']}", json=patch, headers=read).status_code == 403
    write = bearer(settings, "write")
    assert client.patch(f"/api/v1/items/{item['id']}", json=patch, headers=write).status_code == 200
    assert client.get(f"/api/v1/items/{item['id']}", headers=write).status_code == 403


def test_expired_tokens_are_refused(settings: Settings, client: TestClient, token: str) -> None:
    soon = bearer(settings, *ALL, expires=datetime.now(UTC) + timedelta(hours=1))
    assert client.get("/api/v1/items", headers=soon).status_code == 200
    with connection(settings) as conn:
        conn.execute(
            "UPDATE api_token SET expires_at = now() - interval '1 second' "
            "WHERE expires_at IS NOT NULL"
        )
    assert client.get("/api/v1/items", headers=soon).status_code == 401
    with pytest.raises(TokenAdminError):
        create_token(settings, "past", expires_at=datetime.now(UTC) - timedelta(days=1))
    with pytest.raises(TokenAdminError):
        create_token(settings, "naive", expires_at=datetime.now() + timedelta(days=1))
    with pytest.raises(TokenAdminError):
        create_token(settings, "none", scopes=[])
    with pytest.raises(TokenAdminError):
        create_token(settings, "bad", scopes=["admin"])


def test_existing_tokens_keep_every_scope(settings: Settings, token: str) -> None:
    with connection(settings) as conn:
        row = conn.execute("SELECT scopes, expires_at FROM api_token").fetchone()
        assert row == {"scopes": list(ALL), "expires_at": None}
        with pytest.raises(Exception, match="api_token_scopes_known"):
            conn.execute("UPDATE api_token SET scopes = '{admin}'")


def test_web_ui_creates_scoped_tokens(settings: Settings, client: TestClient, token: str) -> None:
    set_password(settings, "atlas", PASSWORD, None)
    client.post("/api/v1/session", json={"username": "atlas", "password": PASSWORD}, headers=CSRF)
    expires = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    created = client.post(
        "/api/v1/tokens",
        json={"name": "iPhone", "scopes": ["capture"], "expires_at": expires},
        headers=CSRF,
    )
    assert created.status_code == 201
    body = created.json()
    assert body["scopes"] == ["capture"] and body["expires_at"] is not None
    listed = {row["name"]: row for row in client.get("/api/v1/tokens").json()}
    assert listed["iPhone"]["scopes"] == ["capture"] and listed["initial"]["scopes"] == list(ALL)
    full = client.post("/api/v1/tokens", json={"name": "laptop"}, headers=CSRF).json()
    assert full["scopes"] == list(ALL)
    for bad in (
        {"name": "x", "scopes": []},
        {"name": "x", "scopes": ["admin"]},
        {"name": "x", "expires_at": "2020-01-01T00:00:00Z"},
        {"name": "x", "expires_at": "2099-01-01T00:00:00"},
    ):
        assert client.post("/api/v1/tokens", json=bad, headers=CSRF).status_code == 422, bad
    assert client.get("/api/v1/session").json()["scopes"] == list(ALL)


def test_cli_creates_scoped_tokens(
    settings: Settings,
    token: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        "sys.argv",
        [
            "bag",
            "token",
            "create",
            "--name",
            "shortcut",
            "--scope",
            "capture",
            "--expires-days",
            "90",
        ],
    )
    main()
    created = json.loads(capsys.readouterr().out)
    assert created["scopes"] == ["capture"] and created["token"]
    expires = datetime.fromisoformat(created["expires_at"])
    assert timedelta(days=89) < expires - datetime.now(UTC) < timedelta(days=91)
    monkeypatch.setattr("sys.argv", ["bag", "token", "create", "--name", "all"])
    main()
    assert json.loads(capsys.readouterr().out)["scopes"] == list(ALL)
    monkeypatch.setattr(
        "sys.argv", ["bag", "token", "create", "--name", "x", "--expires-days", "0"]
    )
    with pytest.raises(SystemExit):
        main()

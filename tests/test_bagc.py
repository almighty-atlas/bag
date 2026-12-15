"""bagc, the command-line client (vision C-03, clients/cli), against the real app."""

import io
import json
import os
import stat
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import pytest
from bag.config import Settings
from bag.db import connection
from bag.storage import FileSystemStorage
from bag.tokens import create_token
from bag.worker import Worker
from bagc import config
from bagc.cli import run
from bagc.http import Client, NetworkError, Response, Transport
from fastapi.testclient import TestClient
from helpers import PNG, drain

BASE = "https://bag.test"


class Wire:
    """Transport into the TestClient app, with scripted failures: 'down' before the
    request reaches the server, 'lost' after the server handled it."""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.failures: list[str] = []
        self.keys: list[str | None] = []

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> Response:
        assert url.startswith(BASE)
        self.keys.append(headers.get("Idempotency-Key"))
        failure = self.failures.pop(0) if self.failures else None
        if failure == "down":
            raise NetworkError("Connection refused")
        answer = self.client.request(method, url[len(BASE) :], headers=dict(headers), content=body)
        if failure == "lost":
            raise NetworkError("Connection reset by peer")
        return Response(
            answer.status_code, answer.content, {k.lower(): v for k, v in answer.headers.items()}
        )


class Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("BAG_TOKEN", raising=False)
    monkeypatch.delenv("BAG_URL", raising=False)
    monkeypatch.setattr(config, "keyring_available", lambda: False)
    return tmp_path


def bagc(
    wire: Transport, *argv: str, stdin: io.StringIO | None = None
) -> tuple[int, str, str, list[str]]:
    out, err = io.StringIO(), io.StringIO()
    opened: list[str] = []
    code = run(
        list(argv),
        stdin=stdin if stdin is not None else Tty(),
        stdout=out,
        stderr=err,
        transport=wire,
        open_browser=opened.append,
        ask_token=lambda prompt: "",
    )
    return code, out.getvalue(), err.getvalue(), opened


def login(wire: Wire, secret: str) -> None:
    code, out, err, _ = bagc(wire, "login", "--url", BASE + "/", stdin=io.StringIO(secret))
    assert code == 0, err


def items(settings: Settings) -> list[dict[str, object]]:
    with connection(settings) as conn:
        return [
            dict(row)
            for row in conn.execute(
                "SELECT kind, source, content, source_url, user_note, original_filename, "
                "captured_at FROM item ORDER BY created_at, id"
            ).fetchall()
        ]


def test_login_stores_url_and_a_private_token_file(
    settings: Settings, client: TestClient, token: str, home: Path
) -> None:
    wire = Wire(client)
    code, out, _, _ = bagc(wire, "login", "--url", BASE + "/", stdin=io.StringIO(token + "\n"))
    assert code == 0
    assert "token stored in" in out and "capture, read, write" in out
    assert (home / "config/bag/client.toml").read_text() == f'url = "{BASE}"\n'
    secret = home / "config/bag/token"
    assert stat.S_IMODE(secret.stat().st_mode) == 0o600
    assert config.read_token(BASE).value == token

    # A token file others can read is refused, like ssh does.
    os.chmod(secret, 0o644)
    code, _, err, _ = bagc(wire, "whoami")
    assert code == 2 and "chmod 600" in err

    # A wrong token is never stored.
    secret.unlink()
    code, _, err, _ = bagc(wire, "login", stdin=io.StringIO("bag_wrong"))
    assert code == 1 and "bagc login" in err
    assert not secret.exists()


def test_add_text_links_files_and_stdin(
    settings: Settings, client: TestClient, token: str, home: Path, tmp_path: Path
) -> None:
    wire = Wire(client)
    login(wire, token)
    picture = tmp_path / "Quittung März.png"
    picture.write_bytes(PNG)
    code, out, err, _ = bagc(
        wire,
        "add",
        "-t",
        "Idee",
        "https://example.org/a",
        str(picture),
        "-",
        "--note",
        "aus dem Terminal",
        "--captured-at",
        "2025-03-01T10:00:00+01:00",
        stdin=io.StringIO("von stdin\nzweite Zeile\n"),
    )
    assert code == 0, err
    assert out.count("Saved ") == 4
    stored = items(settings)
    assert [row["kind"] for row in stored] == ["text", "url", "image", "text"]
    assert {row["source"] for row in stored} == {"cli"}
    assert {row["user_note"] for row in stored} == {"aus dem Terminal"}
    assert stored[2]["original_filename"] == "Quittung März.png"
    assert stored[3]["content"] == "von stdin\nzweite Zeile\n"
    assert {row["captured_at"] for row in stored} == {
        datetime.fromisoformat("2025-03-01T10:00:00+01:00")
    }


def test_add_retries_with_the_same_key_and_never_stores_twice(
    settings: Settings, client: TestClient, token: str, home: Path
) -> None:
    wire = Wire(client)
    waits: list[float] = []
    keys = iter(["0193b6f0-0000-7000-8000-000000000001"])
    api = Client(BASE, token, wire, sleep=waits.append, new_key=lambda: next(keys))
    wire.failures = ["down", "lost"]
    result = api.capture("text", "nur einmal")
    assert len(items(settings)) == 1
    assert wire.keys == ["0193b6f0-0000-7000-8000-000000000001"] * 3
    assert waits == [1.0, 2.0]
    assert result["id"]

    # After three retries it gives up with exit code 3; whatever reached the server stays once.
    login(wire, token)
    wire.failures = ["lost", "down", "down", "down"]
    code, _, err, _ = bagc(wire, "add", "-t", "zweimal verloren")
    assert code == 3 and "not reachable" in err
    assert len(set(wire.keys[-4:])) == 1
    assert [row["content"] for row in items(settings)].count("zweimal verloren") == 1


def test_refusals_are_not_retried(client: TestClient, token: str, home: Path) -> None:
    wire = Wire(client)
    login(wire, token)
    sent = len(wire.keys)
    code, out, err, _ = bagc(wire, "add", "https://", "--json")
    # "https://" is no URL and no file: refused before anything is sent.
    assert code == 2 and "No such file" in err
    code, out, err, _ = bagc(wire, "add", "-t", "a\x00b", "--json")
    assert code == 1
    assert json.loads(out)[0]["status"] == 422
    assert len(wire.keys) == sent + 1


def test_find_get_and_open(
    settings: Settings, client: TestClient, token: str, home: Path, tmp_path: Path
) -> None:
    wire = Wire(client)
    login(wire, token)
    picture = tmp_path / "bild.png"
    picture.write_bytes(PNG)
    _, out, _, _ = bagc(wire, "add", "-t", "Steuer 2025 Belege", str(picture), "--json")
    text_id, file_id = (row["id"] for row in json.loads(out))
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))

    code, out, _, _ = bagc(wire, "find", "steuer", "2025")
    assert code == 0 and out.startswith(text_id)
    code, out, _, _ = bagc(wire, "find", "steuer", "--json")
    assert [row["id"] for row in json.loads(out)] == [text_id]
    code, _, err, _ = bagc(wire, "find", "gibtsnicht")
    assert code == 0 and "Nothing found" in err

    code, out, _, _ = bagc(wire, "get", text_id, "-o", "-")
    assert out == "Steuer 2025 Belege\n"
    target = tmp_path / "kopie.png"
    assert bagc(wire, "get", file_id, "-o", str(target))[0] == 0
    assert target.read_bytes() == PNG

    os.chdir(tmp_path / "config")
    assert bagc(wire, "get", file_id, "-O")[0] == 0
    assert (tmp_path / "config" / "bild.png").read_bytes() == PNG
    code, _, err, _ = bagc(wire, "get", file_id, "-O")
    assert code == 2 and "exists" in err

    code, out, _, opened = bagc(wire, "open", file_id)
    assert opened == [f"{BASE}/#/items/{file_id}"]
    assert bagc(wire, "open", "../etc")[0] == 2


def test_capture_only_token_and_environment_token(
    settings: Settings, client: TestClient, token: str, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wire = Wire(client)
    login(wire, token)
    _, secret = create_token(settings, "script", scopes=("capture",))
    monkeypatch.setenv("BAG_TOKEN", secret.get_secret_value())
    code, out, _, _ = bagc(wire, "whoami")
    assert code == 0 and "Scopes: capture" in out
    assert bagc(wire, "add", "-t", "nur rein")[0] == 0
    code, _, err, _ = bagc(wire, "find", "rein")
    assert code == 1 and "lacks the read scope" in err


def test_no_configuration_says_what_to_do(home: Path, client: TestClient) -> None:
    code, _, err, _ = bagc(Wire(client), "find", "x")
    assert code == 2 and "bagc login --url" in err
    code, _, err, _ = bagc(Wire(client), "add")
    assert code == 2 and "Nothing to add" in err


def test_remote_name_stays_in_the_directory() -> None:
    from bagc.cli import remote_name

    assert remote_name("attachment; filename*=UTF-8''..%2F..%2Fevil.sh") == "evil.sh"
    assert remote_name("attachment; filename*=UTF-8''..") is None
    assert remote_name("attachment") is None

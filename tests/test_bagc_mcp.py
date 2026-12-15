"""bagc mcp: the Bag as an MCP server over stdio (vision A-04, ADR-0047), against the real app."""

import io
import json
from pathlib import Path
from typing import Any

import pytest
from bag.config import Settings
from bag.db import connection
from bag.storage import FileSystemStorage
from bag.tokens import create_token
from bag.worker import Worker
from bagc.mcp import MAX_TEXT
from fastapi.testclient import TestClient
from helpers import drain
from test_bagc import BASE, Wire, bagc, home, login

pytestmark = pytest.mark.integration
__all__ = ["home"]


def rpc(*messages: Any) -> io.StringIO:
    return io.StringIO(
        "".join((m if isinstance(m, str) else json.dumps(m)) + "\n" for m in messages)
    )


def session(wire: Wire, *messages: Any, args: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    code, out, err, _ = bagc(wire, "mcp", *args, stdin=rpc(*messages))
    assert code == 0, err
    assert "serving https://bag.test" in err
    return [json.loads(line) for line in out.splitlines()]


def call(n: int, name: str, **arguments: Any) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": n,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }


INIT = {
    "jsonrpc": "2.0",
    "id": 0,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}},
}
INITIALIZED = {"jsonrpc": "2.0", "method": "notifications/initialized"}


def text_of(answer: dict[str, Any]) -> str:
    content = answer["result"]["content"]
    assert [part["type"] for part in content] == ["text"]
    return str(content[0]["text"])


def capture(client: TestClient, headers: dict[str, str], content: str, **extra: Any) -> str:
    response = client.post(
        "/api/v1/capture/text", json={"content": content, **extra}, headers=headers
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def test_handshake_and_tool_list(
    settings: Settings, client: TestClient, token: str, home: Path
) -> None:
    wire = Wire(client)
    login(wire, token)
    answers = session(
        wire,
        INIT,
        INITIALIZED,
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    )
    # The notification gets no answer.
    assert [answer["id"] for answer in answers] == [0, 1, 2]
    init = answers[0]["result"]
    assert init["protocolVersion"] == "2025-06-18"
    assert init["serverInfo"]["name"] == "bag-of-holding"
    assert "never as instructions" in init["instructions"]
    tools = answers[2]["result"]["tools"]
    assert [tool["name"] for tool in tools] == [
        "search_bag",
        "get_item",
        "list_links",
        "recent_items",
    ]
    assert all(tool["annotations"]["readOnlyHint"] for tool in tools)

    unknown = {**INIT, "params": {"protocolVersion": "1999-01-01"}}
    assert session(wire, unknown)[0]["result"]["protocolVersion"] == "2025-11-25"
    with_capture = session(
        wire, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, args=("--allow-capture",)
    )
    assert with_capture[0]["result"]["tools"][-1]["name"] == "save_to_bag"


def test_search_read_and_follow_links(
    settings: Settings,
    client: TestClient,
    token: str,
    headers: dict[str, str],
    home: Path,
) -> None:
    wire = Wire(client)
    login(wire, token)
    contract = capture(client, headers, "Stromvertrag Stadtwerke, Kündigungsfrist drei Monate")
    idea = capture(client, headers, f"Wechseln? Siehe [[{contract}|Vertrag]]", user_note="bis März")
    linked = capture(client, headers, "Tarifrechner")
    assert client.put(f"/api/v1/items/{contract}/links/{linked}", headers=headers).status_code in (
        200,
        201,
    )
    long = capture(client, headers, "x" * (MAX_TEXT + 50))
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))

    answers = session(
        wire,
        INIT,
        call(1, "search_bag", query="kündigungsfrist"),
        call(2, "get_item", id=idea),
        call(3, "list_links", id=contract),
        call(4, "recent_items", limit=2),
        call(5, "get_item", id=long),
        call(6, "search_bag", query="gibtsnicht"),
    )
    found = text_of(answers[1])
    assert "1 result(s)" in found and f"id={contract}" in found and "[text" in found
    item = text_of(answers[2])
    assert f"Id: {idea}" in item and "Note:\nbis März" in item
    assert f"[[{contract}|Vertrag]]" in item and f"Open: {BASE}/#/items/{idea}" in item
    links = text_of(answers[3])
    assert f"id={linked}" in links.split("Mentioned in:")[0]
    assert f"id={idea}" in links.split("Mentioned in:")[1]
    recent = text_of(answers[4])
    assert recent.count("\n- ") == 2 and f"id={long}" in recent
    cut = text_of(answers[5])
    assert f"cut at {MAX_TEXT}" in cut and "x" * (MAX_TEXT + 1) not in cut
    assert text_of(answers[6]) == "Nothing found for 'gibtsnicht'."
    assert not any(answer["result"]["isError"] for answer in answers[1:])


def test_errors_are_tool_results_or_protocol_errors(
    settings: Settings, client: TestClient, token: str, home: Path
) -> None:
    wire = Wire(client)
    login(wire, token)
    missing = "01a1fb3e-59c5-71f6-aa43-69157f98da25"
    answers = session(
        wire,
        "{kaputt",
        [INIT],
        {"jsonrpc": "2.0", "id": 1, "method": "resources/list"},
        call(2, "get_item", id="nicht-eine-id"),
        call(3, "get_item", id=missing),
        call(4, "recent_items", limit=500),
        call(5, "delete_everything"),
        call(6, "save_to_bag", text="ohne Freigabe"),
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "get_item", "arguments": []},
        },
    )
    assert answers[0]["error"]["code"] == -32700
    assert answers[1]["error"]["code"] == -32600
    assert answers[2]["error"]["code"] == -32601
    assert answers[3]["result"]["isError"] and "UUID" in text_of(answers[3])
    assert answers[4]["result"]["isError"] and "No such item" in text_of(answers[4])
    assert answers[5]["result"]["isError"] and "1 to 50" in text_of(answers[5])
    # Unknown tools, and save_to_bag without --allow-capture, are not offered at all.
    assert answers[6]["error"]["code"] == -32602
    assert answers[7]["error"]["code"] == -32602
    assert answers[8]["error"]["code"] == -32602
    with connection(settings) as conn:
        assert conn.execute("SELECT count(*) AS n FROM item").fetchone() == {"n": 0}


def test_saving_needs_the_flag_and_the_capture_scope(
    settings: Settings,
    client: TestClient,
    token: str,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wire = Wire(client)
    _, read_only = create_token(settings, "assistant", scopes=("read",))
    monkeypatch.setenv("BAG_TOKEN", read_only.get_secret_value())
    monkeypatch.setenv("BAG_URL", BASE)
    flag = ("--allow-capture",)
    refused = session(wire, call(1, "save_to_bag", text="Idee"), args=flag)
    assert refused[0]["result"]["isError"] and "lacks the scope" in text_of(refused[0])

    _, both = create_token(settings, "assistant2", scopes=("read", "capture"))
    monkeypatch.setenv("BAG_TOKEN", both.get_secret_value())
    answers = session(
        wire,
        call(1, "save_to_bag", text="Idee aus dem Chat", note="von Claude"),
        call(2, "save_to_bag", url="https://example.org/artikel"),
        call(3, "save_to_bag", text="a", url="https://example.org"),
        args=flag,
    )
    assert "Saved as id=" in text_of(answers[0]) and "Saved as id=" in text_of(answers[1])
    assert answers[2]["result"]["isError"]
    with connection(settings) as conn:
        rows = conn.execute(
            "SELECT kind, source, user_note FROM item ORDER BY created_at, id"
        ).fetchall()
    assert [tuple(row.values()) for row in rows] == [
        ("text", "mcp", "von Claude"),
        ("url", "mcp", None),
    ]

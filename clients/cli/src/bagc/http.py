"""A minimal HTTP client for the Bag of Holding API, standard library only."""

from __future__ import annotations

import json
import mimetypes
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlencode

from bagc import __version__

USER_AGENT = f"bagc/{__version__}"
RETRY_STATUSES = frozenset({408, 500, 502, 503, 504})


@dataclass
class Response:
    status: int
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)

    def json(self) -> Any:
        return json.loads(self.body)


class NetworkError(Exception):
    """No answer from the server: connection refused, reset, timed out."""


class ApiError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status
        self.detail = detail


class Transport(Protocol):
    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> Response: ...


def urllib_transport(timeout: float = 60.0) -> Transport:
    def send(method: str, url: str, headers: Mapping[str, str], body: bytes | None) -> Response:
        request = urllib.request.Request(url, data=body, method=method, headers=dict(headers))
        try:
            with urllib.request.urlopen(request, timeout=timeout) as answer:
                return Response(
                    answer.status,
                    answer.read(),
                    {key.lower(): value for key, value in answer.headers.items()},
                )
        except urllib.error.HTTPError as exc:
            with exc:
                return Response(
                    exc.code, exc.read(), {key.lower(): value for key, value in exc.headers.items()}
                )
        except (urllib.error.URLError, OSError) as exc:
            raise NetworkError(str(getattr(exc, "reason", exc))) from exc

    return send


def multipart(fields: Mapping[str, str], file_field: str, path: Path) -> tuple[bytes, str]:
    boundary = f"bagc-{uuid.uuid4().hex}"
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
            + value.encode("utf-8")
            + b"\r\n"
        )
    # Raw UTF-8 with quotes and line breaks escaped, as browsers send it (WHATWG form encoding).
    filename = path.name.replace('"', "%22").replace("\r", "%0D").replace("\n", "%0A")
    parts.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
            f'filename="{filename}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode()
        + path.read_bytes()
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class Client:
    """Bearer-authenticated API calls; captures are retried with the same Idempotency-Key."""

    def __init__(
        self,
        base_url: str,
        token: str,
        transport: Transport | None = None,
        *,
        retries: int = 3,
        backoff: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
        new_key: Callable[[], str] = lambda: str(uuid.uuid4()),
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.transport = transport or urllib_transport()
        self.retries = retries
        self.backoff = backoff
        self.sleep = sleep
        self.new_key = new_key

    def request(
        self,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        content_type: str | None = None,
        headers: Mapping[str, str] | None = None,
        retry: bool = False,
    ) -> Response:
        all_headers = {
            "Authorization": f"Bearer {self.token}",
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            **(headers or {}),
        }
        if content_type:
            all_headers["Content-Type"] = content_type
        attempts = 1 + (self.retries if retry else 0)
        for attempt in range(attempts):
            last = attempt == attempts - 1
            try:
                response = self.transport(method, self.base_url + path, all_headers, body)
            except NetworkError:
                if last:
                    raise
            else:
                if response.status < 400:
                    return response
                if last or response.status not in RETRY_STATUSES:
                    raise ApiError(response.status, detail(response))
            self.sleep(self.backoff * 2**attempt)
        raise AssertionError("unreachable")

    def _json(self, method: str, path: str, payload: Any, **kwargs: Any) -> Any:
        body = json.dumps(payload).encode("utf-8")
        return self.request(
            method, path, body=body, content_type="application/json", **kwargs
        ).json()

    def get_json(self, path: str) -> Any:
        return self.request("GET", path).json()

    def session(self) -> dict[str, Any]:
        result: dict[str, Any] = self.request("GET", "/api/v1/session").json()
        return result

    def capture(
        self,
        kind: str,
        value: str | Path,
        *,
        note: str | None = None,
        captured_at: str | None = None,
        source: str = "cli",
    ) -> dict[str, Any]:
        """One capture; every retry carries the same Idempotency-Key, so it stores at most once."""
        meta: dict[str, Any] = {"source": source}
        if note:
            meta["user_note"] = note
        if captured_at:
            meta["captured_at"] = captured_at
        key = {"Idempotency-Key": self.new_key()}
        if kind == "file":
            assert isinstance(value, Path)
            body, content_type = multipart({"metadata": json.dumps(meta)}, "file", value)
            result: dict[str, Any] = self.request(
                "POST",
                "/api/v1/capture/file",
                body=body,
                content_type=content_type,
                headers=key,
                retry=True,
            ).json()
            return result
        field_name = "url" if kind == "url" else "content"
        created: dict[str, Any] = self._json(
            "POST",
            f"/api/v1/capture/{kind}",
            {**meta, field_name: str(value)},
            headers=key,
            retry=True,
        )
        return created

    def search(self, query: str, *, kind: str | None = None, limit: int = 20) -> list[Any]:
        params = {"q": query, "limit": str(limit)}
        if kind:
            params["kind"] = kind
        results: list[Any] = self.request("GET", f"/api/v1/search?{urlencode(params)}").json()[
            "results"
        ]
        return results

    def item(self, item_id: str) -> dict[str, Any]:
        result: dict[str, Any] = self.request("GET", f"/api/v1/items/{item_id}").json()
        return result

    def original(self, item_id: str) -> Response | None:
        """The stored original, or None when the item has none (text and links)."""
        try:
            return self.request("GET", f"/api/v1/items/{item_id}/content")
        except ApiError as exc:
            if exc.status == 404 and exc.detail == "Original not found":
                return None
            raise


def detail(response: Response) -> str:
    try:
        value = response.json().get("detail")
    except (ValueError, AttributeError):
        value = None
    if isinstance(value, str):
        return value
    if value is not None:
        return json.dumps(value)
    return response.body[:200].decode("utf-8", "replace") or "no detail"

"""Where bagc finds its server and token.

The server URL lives in `~/.config/bag/client.toml` (`url = "https://…"`). The token is
looked up in this order: the `BAG_TOKEN` environment variable (for scripts), the desktop
keyring through `secret-tool` (libsecret: GNOME Keyring, KeePassXC and others), then the
file `~/.config/bag/token`, which must not be readable by group or others.
`BAG_URL` overrides the configured URL.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

KEYRING_SERVICE = "bag-of-holding"


class ConfigError(Exception):
    """Missing or unsafe configuration; the message says what to do."""


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "bag"


def config_file() -> Path:
    return config_dir() / "client.toml"


def token_file() -> Path:
    return config_dir() / "token"


def normalize_url(url: str) -> str:
    url = url.strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ConfigError(f"Not an http(s) server URL: {url!r}")
    if parts.query or parts.fragment:
        raise ConfigError("The server URL must not contain a query or fragment")
    return url


def read_url() -> str:
    override = os.environ.get("BAG_URL")
    if override:
        return normalize_url(override)
    path = config_file()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError("No server configured: run `bagc login --url https://…`") from None
    except (OSError, tomllib.TOMLDecodeError, UnicodeError) as exc:
        raise ConfigError(f"Cannot read {path}: {exc}") from None
    url = data.get("url")
    if not isinstance(url, str):
        raise ConfigError(f"{path} has no `url`")
    return normalize_url(url)


def write_url(url: str) -> Path:
    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # A JSON string is a valid TOML basic string for any URL that passed normalize_url.
    path.write_text(f"url = {json.dumps(url)}\n", encoding="utf-8")
    return path


def keyring_available() -> bool:
    return shutil.which("secret-tool") is not None


def _keyring(args: list[str], secret: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["secret-tool", *args],
        input=secret,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


@dataclass(frozen=True)
class Token:
    value: str
    origin: str  # "environment", "keyring" or "file"


def read_token(url: str) -> Token:
    env = os.environ.get("BAG_TOKEN")
    if env:
        return Token(env.strip(), "environment")
    if keyring_available():
        try:
            found = _keyring(["lookup", "service", KEYRING_SERVICE, "url", url])
        except (OSError, subprocess.TimeoutExpired):
            found = None
        if found is not None and found.returncode == 0 and found.stdout.strip():
            return Token(found.stdout.strip(), "keyring")
    path = token_file()
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        raise ConfigError("No token: run `bagc login` or set BAG_TOKEN") from None
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise ConfigError(f"{path} is readable by others; run `chmod 600 {path}`")
    value = path.read_text(encoding="utf-8").strip()
    if not value:
        raise ConfigError(f"{path} is empty")
    return Token(value, "file")


def store_token(url: str, token: str, *, prefer_keyring: bool = True) -> str:
    """Stores the token; returns where ("keyring" or the file path)."""
    if prefer_keyring and keyring_available():
        try:
            done = _keyring(
                ["store", "--label=Bag of Holding", "service", KEYRING_SERVICE, "url", url], token
            )
        except (OSError, subprocess.TimeoutExpired):
            done = None
        if done is not None and done.returncode == 0:
            return "keyring"
    path = token_file()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Created with 0600 from the start, so the secret is never briefly world-readable.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(token + "\n")
    os.chmod(path, 0o600)
    return str(path)


def forget_token(url: str) -> list[str]:
    """Removes stored tokens for this server; returns what was removed."""
    removed = []
    if keyring_available():
        try:
            if _keyring(["clear", "service", KEYRING_SERVICE, "url", url]).returncode == 0:
                removed.append("keyring")
        except (OSError, subprocess.TimeoutExpired):
            pass
    path = token_file()
    if path.exists():
        path.unlink()
        removed.append(str(path))
    return removed

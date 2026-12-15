import io
import json
import os
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from bag.cli import main
from bag.config import Settings
from bag.db import connection
from bag.fsck import PREFIX_SPACE, check, default_offset, in_sample
from bag.ids import uuid7
from bag.maintenance import MaintenanceLoop
from bag.storage import FileSystemStorage
from bag.worker import Worker
from fastapi.testclient import TestClient
from helpers import PDF, PNG, drain


def age(path: Path, hours: float) -> None:
    stamp = time.time() - hours * 3600
    os.utime(path, (stamp, stamp))


def files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def run_cli(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *args: str,
) -> tuple[int, str]:
    monkeypatch.setenv("BAG_STORAGE_PATH", str(settings.storage_path))
    monkeypatch.setattr("sys.argv", ["bag", "fsck", *args])
    with pytest.raises(SystemExit) as exited:
        main()
    code = exited.value.code
    return (code if isinstance(code, int) else 0), capsys.readouterr().out


# --- sampling (no database) ---------------------------------------------------------------


def test_sample_is_deterministic_and_consecutive_days_cover_every_prefix() -> None:
    digests = [f"{prefix:04x}" + "0" * 60 for prefix in range(PREFIX_SPACE)]
    day = datetime(2026, 12, 15, tzinfo=UTC)
    covered = [0] * PREFIX_SPACE
    for n in range(10):
        offset = default_offset(0.1, day + timedelta(days=n))
        assert offset == default_offset(0.1, day + timedelta(days=n))
        picked = [i for i, digest in enumerate(digests) if in_sample(digest, 0.1, offset)]
        assert abs(len(picked) - PREFIX_SPACE / 10) <= 1
        for i in picked:
            covered[i] += 1
    assert min(covered) == 1  # ten nights verify everything, nothing twice but the seam
    assert sum(covered) - PREFIX_SPACE <= 10
    assert all(in_sample(d, 1.0, 0.7) for d in digests[:100])
    assert default_offset(1.0) == 0.0


# --- the checks ---------------------------------------------------------------------------


@pytest.fixture
def bag(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> Iterator[tuple[FileSystemStorage, dict[str, str]]]:
    storage = FileSystemStorage(settings.storage_path)
    ids = {
        "text": client.post(
            "/api/v1/capture/text", json={"content": "Ein Text"}, headers=headers
        ).json()["id"],
        "pdf": client.post(
            "/api/v1/capture/file", headers=headers, files={"file": ("a.pdf", PDF)}
        ).json()["id"],
        "png": client.post(
            "/api/v1/capture/file", headers=headers, files={"file": ("b.png", PNG)}
        ).json()["id"],
    }
    drain(Worker(settings, storage))
    yield storage, ids


def object_path(settings: Settings, storage: FileSystemStorage, item_id: str) -> Path:
    with connection(settings) as conn:
        row = conn.execute(
            "SELECT storage_key FROM blob WHERE item_id = %s AND role = 'original'", (item_id,)
        ).fetchone()
    assert row is not None
    return storage.root / str(row["storage_key"])


def test_clean_bag_is_ok(
    settings: Settings,
    bag: tuple[FileSystemStorage, dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    storage, _ = bag
    report = check(settings, storage)
    assert report.status == "ok" and report.exit_code == 0 and report.findings == []
    assert report.checked["objects"] == 3  # two originals and one thumbnail
    assert report.checked["objects_hashed"] == 3 and report.checked["items"] == 3

    code, out = run_cli(settings, monkeypatch, capsys, "--json")
    assert code == 0
    assert json.loads(out)["status"] == "ok"
    code, out = run_cli(settings, monkeypatch, capsys)
    assert code == 0 and out.startswith("fsck: ok (3 objects, 3 re-hashed")


def test_missing_and_corrupt_objects_are_critical_and_left_alone(
    settings: Settings,
    bag: tuple[FileSystemStorage, dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    storage, ids = bag
    pdf = object_path(settings, storage, ids["pdf"])
    png = object_path(settings, storage, ids["png"])
    pdf.unlink()
    damaged = bytearray(png.read_bytes())
    damaged[100] ^= 0x01  # one flipped bit, same size
    png.write_bytes(bytes(damaged))
    before = files(storage.root)

    report = check(settings, storage)
    found = {finding.check: finding for finding in report.findings}
    assert report.status == "critical" and report.exit_code == 2
    assert found["missing_object"].examples == [pdf.relative_to(storage.root).as_posix()]
    assert found["corrupt_object"].examples == [png.relative_to(storage.root).as_posix()]
    assert files(storage.root) == before  # fsck reports, it never repairs

    code, out = run_cli(settings, monkeypatch, capsys, "--json")
    assert code == 2
    checks = {finding["check"] for finding in json.loads(out)["findings"]}
    assert checks == {"missing_object", "corrupt_object"}


def test_sample_limits_only_rehashing(
    settings: Settings, bag: tuple[FileSystemStorage, dict[str, str]]
) -> None:
    storage, ids = bag
    png = object_path(settings, storage, ids["png"])
    png.write_bytes(png.read_bytes()[:-1])  # truncated
    digest = png.name
    position = int(digest[:4], 16) / PREFIX_SPACE
    outside = check(settings, storage, sample=0.01, sample_offset=position + 0.5)
    assert outside.status == "ok" and outside.checked["objects_hashed"] < 3
    inside = check(settings, storage, sample=0.01, sample_offset=position)
    assert [f.check for f in inside.findings] == ["corrupt_object"]
    pdf = object_path(settings, storage, ids["pdf"])
    pdf.unlink()
    # Existence is always checked, whatever the sample.
    assert "missing_object" in {
        f.check
        for f in check(settings, storage, sample=0.01, sample_offset=position + 0.5).findings
    }


def test_old_orphans_and_upload_leftovers_are_warnings(
    settings: Settings, bag: tuple[FileSystemStorage, dict[str, str]]
) -> None:
    storage, _ = bag
    old = storage.put(io.BytesIO(b"nobody refers to me"), 100)
    fresh = storage.put(io.BytesIO(b"maybe a capture in flight"), 100)
    age(storage.root / old.storage_key, 2)
    leftover = storage.root / ".upload-crashed"
    leftover.write_bytes(b"partial")
    age(leftover, 2)
    (storage.root / ".upload-current").write_bytes(b"still writing")

    report = check(settings, storage)
    found = {finding.check: finding.examples for finding in report.findings}
    assert report.status == "warning" and report.exit_code == 1
    assert found == {"unreferenced_object": [old.storage_key], "upload_leftover": [leftover.name]}
    assert (storage.root / fresh.storage_key).exists() and leftover.exists()

    with connection(settings) as conn:
        owner = conn.execute('SELECT id FROM "user"').fetchone()
    assert owner is not None
    # Objects are shared between owners, so an owner-scoped check skips the orphan scan.
    assert check(settings, storage, owner_id=owner["id"]).status == "ok"


def test_queue_and_search_problems_are_warnings(
    settings: Settings, bag: tuple[FileSystemStorage, dict[str, str]]
) -> None:
    storage, ids = bag
    with connection(settings) as conn:
        owner = conn.execute('SELECT id FROM "user"').fetchone()
        assert owner is not None
        stuck = uuid7()
        conn.execute(
            "INSERT INTO job (id, owner_id, item_id, processor, status, attempts, max_attempts, "
            "lease_expires_at, worker_id) VALUES (%s, %s, %s, 'thumbnail', 'running', 1, 3, "
            "now() - make_interval(secs => %s), 'gone')",
            (stuck, owner["id"], ids["png"], settings.job_lease_seconds * 4),
        )
        conn.execute(
            "UPDATE processing_run SET status = 'pending' WHERE item_id = %s "
            "AND processor = 'language'",
            (ids["pdf"],),
        )
        # The search columns are trigger-maintained; switch the trigger off to break one.
        conn.execute("ALTER TABLE item DISABLE TRIGGER item_search_before")
        conn.execute("UPDATE item SET search_vector = ''::tsvector WHERE id = %s", (ids["text"],))
        conn.execute("ALTER TABLE item ENABLE TRIGGER item_search_before")

    report = check(settings, storage)
    found = {finding.check: finding.examples for finding in report.findings}
    assert report.status == "warning"
    assert found == {
        "stuck_job": [str(stuck)],
        # The stuck job is still active, so only the PDF's language run is jobless.
        "run_without_job": [ids["pdf"]],
        "empty_search_vector": [ids["text"]],
    }


def test_cli_rejects_bad_arguments_and_reports_failures(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("sys.argv", ["bag", "fsck", "--sample", "0"])
    with pytest.raises(SystemExit) as exited:
        main()
    assert exited.value.code == 3
    monkeypatch.setenv("BAG_DATABASE_URL", "postgresql://bag:wrong@127.0.0.1:1/nothing_test")
    monkeypatch.setattr("sys.argv", ["bag", "fsck"])
    with pytest.raises(SystemExit) as exited:
        main()
    assert exited.value.code == 3
    assert "did not complete" in capsys.readouterr().err


def test_maintenance_runs_a_sampled_fsck_and_logs_findings(
    settings: Settings,
    bag: tuple[FileSystemStorage, dict[str, str]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    storage, _ = bag
    loop = MaintenanceLoop(settings.model_copy(update={"fsck_sample": 1.0}), storage)
    assert loop.run_once()["fsck_exit_code"] == 0
    leftover = storage.root / ".upload-crashed"
    leftover.write_bytes(b"partial")
    age(leftover, 2)
    caplog.clear()
    # gc runs first and removes the leftover, so the check after it stays clean...
    assert loop.run_once()["fsck_exit_code"] == 0
    assert not leftover.exists()
    # ...while damage that gc cannot touch is logged by name and count only.
    with connection(settings) as conn:
        key = conn.execute("SELECT storage_key FROM blob LIMIT 1").fetchone()
    assert key is not None
    (storage.root / str(key["storage_key"])).unlink()
    caplog.clear()
    assert loop.run_once()["fsck_exit_code"] == 2
    findings = [r for r in caplog.records if r.getMessage() == "fsck_finding"]
    assert [(r.__dict__["check"], r.__dict__["count"]) for r in findings] == [("missing_object", 1)]
    off = MaintenanceLoop(settings.model_copy(update={"fsck_sample": 0.0}), storage)
    assert "fsck_exit_code" not in off.run_once()

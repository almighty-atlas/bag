"""Imports from the old world: bookmarks, read-later services, note apps (C-09, ADR-0042)."""

import base64
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from bag.config import Settings
from bag.db import connection
from bag.legacy import (
    FORMATS,
    LegacyImportError,
    capture_id,
    import_legacy,
    parse_bookmarks,
    parse_enex,
    parse_folder,
    parse_instapaper,
    parse_keep,
    parse_pocket,
    parse_raindrop,
    parse_telegram,
)
from bag.storage import FileSystemStorage
from fastapi.testclient import TestClient
from helpers import PNG
from test_search_fields import found

BOOKMARKS = """<!DOCTYPE NETSCAPE-Bookmark-file-1>
<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">
<TITLE>Bookmarks</TITLE>
<H1>Bookmarks</H1>
<DL><p>
    <DT><H3 ADD_DATE="1600000000" PERSONAL_TOOLBAR_FOLDER="true">Lesezeichen-Symbolleiste</H3>
    <DL><p>
        <DT><A HREF="https://example.org/zug" ADD_DATE="1577880000"
            TAGS="bahn,reise">Zugfahrt &amp; Plan</A>
        <DD>Sparpreise früh buchen
        <DT><H3>Rezepte</H3>
        <DL><p>
            <DT><A HREF="https://example.org/brot" ADD_DATE="1609495200000">Brot backen</A>
        </DL><p>
        <DT><A HREF="https://example.org/oben">Wieder oben</A>
    </DL><p>
    <DT><A HREF="javascript:alert(1)">Bookmarklet</A>
</DL><p>
"""


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# --- parsers (no database) --------------------------------------------------------------------


def test_bookmarks_keep_folder_tags_dates_and_descriptions(tmp_path: Path) -> None:
    entries = list(parse_bookmarks(write(tmp_path / "b.html", BOOKMARKS)))
    by_url = {entry.content: entry for entry in entries}
    zug = by_url["https://example.org/zug"]
    assert zug.title == "Zugfahrt & Plan" and zug.tags == ["bahn", "reise"]
    assert zug.note == "Sparpreise früh buchen"
    # The toolbar is a root, not a collection; real folders are.
    assert zug.collections == []
    assert zug.captured_at == datetime(2020, 1, 1, 12, 0, tzinfo=UTC)
    brot = by_url["https://example.org/brot"]
    assert brot.collections == ["Rezepte"]
    # Milliseconds are recognised.
    assert brot.captured_at == datetime(2021, 1, 1, 10, 0, tzinfo=UTC)
    assert by_url["https://example.org/oben"].collections == []
    assert by_url["https://example.org/oben"].captured_at is None
    # A bookmarklet is read, and refused at capture time.
    assert "javascript:alert(1)" in by_url
    with pytest.raises(LegacyImportError):
        list(parse_bookmarks(write(tmp_path / "leer.html", "<html>nichts</html>")))


def test_read_later_csv_exports(tmp_path: Path) -> None:
    pocket = write(
        tmp_path / "pocket.csv",
        "title,url,time_added,cursor,tags,status\n"
        "Artikel,https://example.org/a,1700000000,x,lesen|später,unread\n",
    )
    [entry] = list(parse_pocket(pocket))
    assert (entry.title, entry.content, entry.tags) == (
        "Artikel",
        "https://example.org/a",
        ["lesen", "später"],
    )
    assert entry.captured_at == datetime.fromtimestamp(1700000000, UTC)

    raindrop = write(
        tmp_path / "raindrop.csv",
        "id,title,note,excerpt,url,folder,tags,created,cover,highlights,favorite\n"
        '42,Werkzeug,Meine Notiz,Kurz,https://example.org/w,Haus,"diy, garage",'
        "2023-05-01T10:00:00.000Z,,Markiert,false\n"
        "43,Lose,,,https://example.org/l,Unsorted,,2023-05-02T10:00:00Z,,,false\n",
    )
    first, second = parse_raindrop(raindrop)
    assert first.key == "42" and first.collections == ["Haus"] and first.tags == ["diy", "garage"]
    assert first.note == "Meine Notiz\n\nKurz\n\nMarkiert"
    assert first.captured_at == datetime(2023, 5, 1, 10, 0, tzinfo=UTC)
    assert second.collections == []

    instapaper = write(
        tmp_path / "instapaper.csv",
        "URL,Title,Selection,Folder,Timestamp,Tags\n"
        'https://example.org/i,Essay,Ein Zitat,Philosophie,1600000000,"[""denken""]"\n'
        "https://example.org/j,Kurz,,Unread,1600000001,\n",
    )
    essay, short = parse_instapaper(instapaper)
    assert essay.collections == ["Philosophie"] and essay.tags == ["denken"]
    assert essay.note == "Ein Zitat" and short.collections == []

    with pytest.raises(LegacyImportError, match="missing column"):
        list(parse_raindrop(write(tmp_path / "falsch.csv", "a,b\n1,2\n")))


def test_keep_notes_lists_labels_and_attachments(tmp_path: Path) -> None:
    keep = tmp_path / "Keep"
    (keep / "foto.png").parent.mkdir(parents=True)
    (keep / "foto.png").write_bytes(PNG)
    (tmp_path / "geheim.txt").write_text("außerhalb")
    write(
        keep / "Einkauf.json",
        json.dumps(
            {
                "title": "Einkauf",
                "textContent": "",
                "listContent": [
                    {"text": "Milch", "isChecked": True},
                    {"text": "Brot", "isChecked": False},
                ],
                "labels": [{"name": "Haushalt"}],
                "createdTimestampUsec": 1650000000000000,
                "attachments": [
                    {"filePath": "foto.png", "mimetype": "image/png"},
                    {"filePath": "../geheim.txt", "mimetype": "text/plain"},
                    {"filePath": "/etc/passwd", "mimetype": "text/plain"},
                ],
                "isTrashed": False,
            }
        ),
    )
    write(keep / "Weg.json", json.dumps({"title": "x", "textContent": "y", "isTrashed": True}))
    write(keep / "Labels.json", json.dumps([{"name": "kein Notiz-Objekt"}]))
    [entry] = list(parse_keep(keep))
    assert entry.content == "☑ Milch\n☐ Brot" and entry.title == "Einkauf"
    assert entry.tags == ["Haushalt"]
    assert entry.captured_at == datetime.fromtimestamp(1650000000, UTC)
    # Only the file inside the export folder is taken.
    assert [a.filename for a in entry.attachments] == ["foto.png"]
    with pytest.raises(LegacyImportError):
        list(parse_keep(tmp_path / "leer"))


ENEX = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE en-export SYSTEM "http://xml.evernote.com/pub/evernote-export4.dtd">
<en-export export-date="20240101T000000Z" application="Evernote">
  <note>
    <title>Mietvertrag Notizen</title>
    <created>20190315T081500Z</created>
    <tag>wohnung</tag><tag>vertrag</tag>
    <note-attributes><source-url>https://example.org/miete</source-url></note-attributes>
    <content><![CDATA[<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE en-note SYSTEM "http://xml.evernote.com/pub/enml2.dtd">
<en-note><div>Kaution 3 Monatsmieten</div><div>Kündigungsfrist beachten</div></en-note>]]></content>
    <resource>
      <data encoding="base64">{data}</data>
      <mime>image/png</mime>
      <resource-attributes><file-name>grundriss.png</file-name></resource-attributes>
    </resource>
  </note>
</en-export>
"""


def test_evernote_notes_with_attachments_and_no_entities(tmp_path: Path) -> None:
    enex = write(tmp_path / "a.enex", ENEX.replace("{data}", base64.b64encode(PNG).decode()))
    [note] = list(parse_enex(enex))
    assert note.content == "Kaution 3 Monatsmieten\nKündigungsfrist beachten"
    assert note.title == "Mietvertrag Notizen" and note.tags == ["vertrag", "wohnung"]
    assert note.note == "Quelle: https://example.org/miete"
    assert note.captured_at == datetime(2019, 3, 15, 8, 15, tzinfo=UTC)
    [picture] = note.attachments
    assert picture.data == PNG and picture.filename == "grundriss.png"
    # A resource over the limit is reported, not decoded.
    [big] = list(parse_enex(enex, max_file_bytes=10))[0].attachments
    assert big.too_large and big.data is None

    bomb = write(
        tmp_path / "bomb.enex",
        '<?xml version="1.0"?>\n<!DOCTYPE en-export [<!ENTITY a "aaaaaaaaaa">'
        '<!ENTITY b "&a;&a;&a;&a;&a;">]>\n<en-export><note><title>&b;</title></note></en-export>',
    )
    with pytest.raises(LegacyImportError, match="entity"):
        list(parse_enex(bomb))
    with pytest.raises(LegacyImportError):
        list(parse_enex(write(tmp_path / "kaputt.enex", "<en-export><note>")))


def test_note_folders_markdown_obsidian_and_html(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    write(
        vault / "Projekte" / "Garten.md",
        "---\ntitle: Gartenplan\ntags: [garten, frühling]\ncreated: 2022-03-01\n---\n"
        "# Beete\nTomaten #gemüse und Kräuter. Kein Tag: a#b, &#123; oder #1.\n",
    )
    write(vault / "Notiz.txt", "Nur ein Gedanke")
    write(
        vault / "Apple" / "Brief.html",
        "<html><head><title>Brief an Oma</title></head><body><p>Liebe Oma</p></body></html>",
    )
    write(vault / ".obsidian" / "config.md", "versteckt")
    write(vault / "bild.png", "kein Text")
    os.symlink(tmp_path, vault / "schleife")
    (vault / "link.md").symlink_to(tmp_path / "aussen.md")
    write(tmp_path / "aussen.md", "außerhalb")

    entries = {entry.key: entry for entry in parse_folder(vault)}
    assert set(entries) == {"Projekte/Garten.md", "Notiz.txt", "Apple/Brief.html"}
    garden = entries["Projekte/Garten.md"]
    assert garden.title == "Gartenplan" and garden.collections == ["Projekte"]
    assert garden.tags == ["frühling", "garten", "gemüse"]
    assert garden.captured_at == datetime(2022, 3, 1, tzinfo=UTC)
    assert garden.content is not None and garden.content.startswith("# Beete")
    note = entries["Notiz.txt"]
    assert note.title == "Notiz" and note.collections == [] and note.captured_at is not None
    letter = entries["Apple/Brief.html"]
    assert letter.title == "Brief an Oma" and letter.content == "Liebe Oma"
    with pytest.raises(LegacyImportError):
        list(parse_folder(write(tmp_path / "datei.md", "x")))


def test_telegram_saved_messages(tmp_path: Path) -> None:
    export = tmp_path / "telegram"
    (export / "photos").mkdir(parents=True)
    (export / "photos" / "p1.png").write_bytes(PNG)
    write(
        export / "result.json",
        json.dumps(
            {
                "name": "Saved Messages",
                "type": "saved_messages",
                "messages": [
                    {"id": 1, "type": "service", "text": ""},
                    {
                        "id": 2,
                        "type": "message",
                        "date": "2021-06-01T12:00:00",
                        "date_unixtime": "1622548800",
                        "text": "https://example.org/artikel",
                    },
                    {
                        "id": 3,
                        "type": "message",
                        "date": "2021-06-02T12:00:00",
                        "forwarded_from": "Kanal",
                        "text": [
                            "Siehe ",
                            {"type": "text_link", "text": "hier", "href": "https://x.example"},
                            " und ",
                            {"type": "bold", "text": "fett"},
                        ],
                        "photo": "photos/p1.png",
                    },
                    {"id": 4, "type": "message", "text": "", "file": "../../etc/passwd"},
                ],
            }
        ),
    )
    link, text = parse_telegram(export)
    assert link.kind == "url" and link.content == "https://example.org/artikel"
    assert link.captured_at == datetime(2021, 6, 1, 12, 0, tzinfo=UTC)
    assert text.kind == "text" and text.content == "Siehe hier (https://x.example) und fett"
    assert text.note == "Weitergeleitet von Kanal"
    assert [a.filename for a in text.attachments] == ["p1.png"]
    with pytest.raises(LegacyImportError):
        list(parse_telegram(write(tmp_path / "x.json", "{}")))


def test_folder_formats_share_their_keys() -> None:
    assert capture_id("obsidian", "a.md") == capture_id("markdown", "a.md")
    assert capture_id("pocket", "https://x") != capture_id("instapaper", "https://x")
    assert set(FORMATS) >= {"bookmarks", "pocket", "evernote", "keep", "telegram"}


# --- into the Bag -----------------------------------------------------------------------------


def rows(settings: Settings) -> list[dict[str, object]]:
    with connection(settings) as conn:
        return list(
            conn.execute(
                "SELECT id, kind, source, title, user_note, captured_at, original_filename, "
                "(SELECT array_agg(t.name ORDER BY t.name) FROM item_tag l JOIN tag t ON "
                "(t.owner_id = l.owner_id AND t.id = l.tag_id) WHERE l.item_id = item.id) AS tags, "
                "(SELECT array_agg(c.name) FROM item_collection l JOIN collection c ON "
                "(c.owner_id = l.owner_id AND c.id = l.collection_id) "
                "WHERE l.item_id = item.id) AS collections FROM item ORDER BY captured_at, id"
            ).fetchall()
        )


@pytest.mark.integration
def test_bookmarks_import_once_with_dates_tags_and_folders(
    settings: Settings, client: TestClient, headers: dict[str, str], tmp_path: Path
) -> None:
    storage = FileSystemStorage(settings.storage_path)
    path = write(tmp_path / "b.html", BOOKMARKS)
    dry = import_legacy(settings, storage, "bookmarks", path, dry_run=True)
    assert dry["read"] == 4 and dry["created"] == 0 and rows(settings) == []

    report = import_legacy(settings, storage, "bookmarks", path)
    assert report["read"] == 4 and report["created"] == 3 and report["invalid"] == 1
    assert report["problems"] == [
        "javascript:alert(1): Value error, An absolute HTTP(S) URL is required"
    ]
    stored = rows(settings)
    by_title = {row["title"]: row for row in stored}
    zug = by_title["Zugfahrt & Plan"]
    assert zug["source"] == "import:bookmarks" and zug["tags"] == ["bahn", "reise"]
    assert zug["user_note"] == "Sparpreise früh buchen"
    assert zug["captured_at"] == datetime(2020, 1, 1, 12, 0, tzinfo=UTC)
    assert by_title["Brot backen"]["collections"] == ["Rezepte"]
    assert found(client, headers, "sparpreise") == [str(zug["id"])]
    assert found(client, headers, "jahr:2020") == [str(zug["id"])]

    again = import_legacy(settings, storage, "bookmarks", path)
    assert again["created"] == 0 and again["existing"] == 3
    assert len(rows(settings)) == 3


@pytest.mark.integration
def test_notes_with_attachments_are_linked(
    settings: Settings, client: TestClient, headers: dict[str, str], tmp_path: Path
) -> None:
    storage = FileSystemStorage(settings.storage_path)
    enex = write(tmp_path / "a.enex", ENEX.replace("{data}", base64.b64encode(PNG).decode()))
    report = import_legacy(settings, storage, "evernote", enex)
    assert (report["created"], report["attachments"]) == (2, 1)
    note, picture = rows(settings)
    assert note["kind"] == "text" and note["title"] == "Mietvertrag Notizen"
    assert picture["kind"] == "image" and picture["original_filename"] == "grundriss.png"
    assert picture["tags"] == ["vertrag", "wohnung"]
    linked = client.get(f"/api/v1/items/{note['id']}/links", headers=headers).json()
    assert [row["id"] for row in linked["items"]] == [str(picture["id"])]
    assert import_legacy(settings, storage, "evernote", enex)["existing"] == 2

    small = settings.model_copy(update={"max_upload_bytes": 10})
    other = write(
        tmp_path / "b.enex",
        ENEX.replace("Mietvertrag", "Kaufvertrag").replace(
            "{data}", base64.b64encode(PNG).decode()
        ),
    )
    assert import_legacy(small, storage, "evernote", other)["too_large"] == 1


@pytest.mark.integration
def test_cli_imports_and_reports_errors(
    settings: Settings,
    headers: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from bag.cli import main

    monkeypatch.setenv("BAG_STORAGE_PATH", str(settings.storage_path))
    vault = tmp_path / "vault"
    write(vault / "Idee.md", "Eine Idee #später")
    monkeypatch.setattr("sys.argv", ["bag", "import", "--from", "obsidian", str(vault)])
    main()
    assert json.loads(capsys.readouterr().out)["created"] == 1
    for argv, message in (
        (["bag", "import", "--from", "pocket", str(tmp_path / "fehlt.csv")], "Path not found"),
        (["bag", "import", "--from", "evernote", str(write(tmp_path / "x.enex", "x"))], "Evernote"),
        (["bag", "import", "--dry-run", str(vault)], "--dry-run needs --from"),
    ):
        monkeypatch.setattr("sys.argv", argv)
        with pytest.raises(SystemExit) as exited:
            main()
        assert exited.value.code == 1
        assert message in capsys.readouterr().err

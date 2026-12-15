"""PDF hits name their page: ADR-0039, vision F-06."""

import pytest
from bag.config import Settings
from bag.db import connection
from bag.storage import FileSystemStorage
from bag.worker import Worker
from fastapi.testclient import TestClient
from helpers import build_pdf, drain
from test_search_fields import add_user, search, text, upload

pytestmark = pytest.mark.integration


def results(client: TestClient, headers: dict[str, str], q: str) -> dict[str, dict[str, object]]:
    return {row["id"]: row for row in search(client, headers, q)["results"]}


def test_a_pdf_hit_names_the_first_page_with_the_word(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    pdf = upload(
        client,
        headers,
        "vertrag.pdf",
        build_pdf("Deckblatt Vertrag", "Inhalt", "Kuendigungsfrist drei Monate", "Anhang Frist"),
    )
    note = text(client, headers, "Kuendigungsfrist beachten")
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))

    found = results(client, headers, "kuendigungsfrist")
    assert found[pdf]["page"] == 3
    assert found[pdf]["snippet"] == "«Kuendigungsfrist» drei Monate"
    # Other kinds, and PDFs found only by their name, carry no page.
    assert found[note]["page"] is None
    assert results(client, headers, "vertrag")[pdf]["page"] == 1
    named = upload(client, headers, "zettel-quartal.pdf", build_pdf("Nichts davon"))
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))
    by_name = results(client, headers, "quartal")[named]
    assert by_name["matched_fields"] == ["filename"] and by_name["page"] is None
    # Of several matching pages the first counts; any query word is enough.
    assert results(client, headers, "anhang monate")[pdf]["page"] == 3


def test_pdfs_extracted_before_page_offsets_have_no_page(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    pdf = upload(client, headers, "alt.pdf", build_pdf("Steuerbescheid alt"))
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))
    with connection(settings) as conn:
        conn.execute("UPDATE item SET metadata = metadata #- '{pdf_text,page_starts}'")
    assert results(client, headers, "steuerbescheid")[pdf]["page"] is None
    # Damaged offsets are ignored rather than failing the search.
    with connection(settings) as conn:
        conn.execute(
            "UPDATE item SET metadata = jsonb_set(metadata, '{pdf_text,page_starts}', "
            "'[\"x\", -1, 99999999999, 0]')"
        )
    assert pdf in results(client, headers, "steuerbescheid")


def page(client: TestClient, headers: dict[str, str], item: str, number: int) -> object:
    response = client.get(f"/api/v1/items/{item}/pages/{number}", headers=headers)
    return response.json() if response.status_code == 200 else response.status_code


def test_the_text_of_one_page_can_be_read(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    pdf = upload(client, headers, "drei.pdf", build_pdf("Eins", "", "Drei Seiten"))
    plain = text(client, headers, "Kein PDF")
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))

    assert page(client, headers, pdf, 1) == {
        "page": 1,
        "pages": 3,
        "extracted_pages": 3,
        "text": "Eins",
    }
    assert page(client, headers, pdf, 2) == {
        "page": 2,
        "pages": 3,
        "extracted_pages": 3,
        "text": "",
    }
    assert page(client, headers, pdf, 3)["text"] == "Drei Seiten"  # type: ignore[index]
    assert page(client, headers, pdf, 4) == 404
    assert page(client, headers, pdf, 0) == 422
    assert page(client, headers, plain, 1) == 404
    other = add_user(settings, "fremd")
    assert page(client, other, pdf, 1) == 404
    client.delete(f"/api/v1/items/{pdf}", headers=headers)
    assert page(client, headers, pdf, 1) == 404


def test_damaged_page_offsets_give_no_page(
    settings: Settings, client: TestClient, headers: dict[str, str]
) -> None:
    pdf = upload(client, headers, "zwei.pdf", build_pdf("Eins", "Zwei"))
    drain(Worker(settings, FileSystemStorage(settings.storage_path)))
    for starts in ("[5, 0]", "[0, 999]", '[0, "5"]', "[true]", '{"a": 1}'):
        with connection(settings) as conn:
            conn.execute(
                "UPDATE item SET metadata = jsonb_set(metadata, '{pdf_text,page_starts}', "
                "%s::jsonb)",
                (starts,),
            )
        assert page(client, headers, pdf, 1) == 404, starts

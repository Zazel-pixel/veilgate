"""Files as Windows programs save them: encodings, line endings, Office formats."""

import zipfile
from pathlib import Path

import pytest

from veilgate import files

pytest.importorskip("mcp")

from veilgate import mcp_server  # noqa: E402
from veilgate.mcp_server import FileVeil, VeilError  # noqa: E402

TEXT = "Contrat de Hélène Dupuis.\r\nMontant : 1 200 €.\r\n"
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'


def docx(path: Path, body: str, **parts: str) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f"<w:document {W}><w:body>{body}</w:body></w:document>")
        for name, content in parts.items():
            z.writestr(f"word/{name}.xml", f"<w:x {W}>{content}</w:x>")
        z.writestr("word/media/image1.png", b"x")
    return path


def para(*runs: str) -> str:
    return "<w:p>" + "".join(f"<w:r><w:t>{r}</w:t></w:r>" for r in runs) + "</w:p>"


@pytest.fixture
def veil(tmp_path, detector) -> FileVeil:
    return FileVeil([tmp_path], detector)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_an_edit_keeps_encoding_and_line_endings(veil, tmp_path, encoding):
    f = tmp_path / "contrat.txt"
    f.write_bytes(TEXT.encode(encoding))
    shown = veil.read(str(f))
    assert "Dupuis" not in shown and "<PERSON_1>" in shown
    veil.edit(str(f), "Montant : 1 200 €.", "Montant : 1 500 €, payé par <PERSON_1>.")
    raw = f.read_bytes()
    assert raw.decode(encoding) == TEXT.replace("1 200 €.", "1 500 €, payé par Hélène Dupuis.")


def test_an_edit_can_span_windows_lines(veil, tmp_path):
    f = tmp_path / "a.txt"
    f.write_bytes(b"un\r\ndeux\r\ntrois\r\n")
    veil.edit(str(f), "un\ndeux", "1\n2")
    assert f.read_bytes() == b"1\r\n2\r\ntrois\r\n"


def test_overwriting_keeps_the_file_s_style_and_loses_no_character(veil, tmp_path):
    f = tmp_path / "a.csv"
    f.write_bytes("é;1\r\n".encode("cp1252"))
    veil.write(str(f), "à;2\n")
    assert f.read_bytes() == "à;2\r\n".encode("cp1252")
    veil.write(str(f), "ł;3\n")
    assert f.read_bytes() == "ł;3\r\n".encode("utf-8-sig")


def test_text_of_another_code_page_is_refused_not_shown_garbled():
    with pytest.raises(files.Unreadable):
        files.decode("Hélène Dupuis, née à Besançon".encode("cp850"))
    with pytest.raises(files.Unreadable):
        files.decode(b"MZ\x00\x01\x02binary")


def test_word_text_split_tables_headers_and_comments(tmp_path, veil):
    table = f"<w:tbl><w:tr><w:tc>{para('Client')}</w:tc><w:tc>{para('Paul Girard')}</w:tc></w:tr></w:tbl>"
    f = docx(
        tmp_path / "lettre.docx",
        # Word splits a name between runs when its formatting or spelling mark changes.
        para("Chère Madame Hél", "ène Dup", "uis,") + table,
        header1=para("Dossier suivi par Marie Lefèvre"),
        comments="<w:comment>" + para("Appeler le 06 12 34 56 78") + "</w:comment>",
    )
    text = files.read(f).text
    assert "Hélène Dupuis" in text and "| Client | Paul Girard |" in text
    shown = veil.read(str(f))
    for value in ("Dupuis", "Girard", "Lefèvre", "06 12"):
        assert value not in shown
    assert "1 picture(s)" in shown
    with pytest.raises(VeilError, match="does not write"):
        veil.write(str(f), "x")


def test_excel_and_powerpoint(tmp_path, veil):
    from openpyxl import Workbook

    book = Workbook()
    book.active.append(["Nom", "Téléphone"])
    book.active.append(["Paul Girard", "06 12 34 56 78"])
    book.save(tmp_path / "clients.xlsx")
    shown = veil.read(str(tmp_path / "clients.xlsx"))
    assert "Nom" in shown and "Girard" not in shown and "06 12" not in shown

    with zipfile.ZipFile(tmp_path / "p.pptx", "w") as z:
        for i in (1, 2, 10):
            z.writestr(
                f"ppt/slides/slide{i}.xml",
                f"<x {A}><a:p><a:r><a:t>Page {i} de Paul Girard</a:t></a:r></a:p></x>",
            )
    text = files.read(tmp_path / "p.pptx").text
    assert text.index("Page 2") < text.index("Page 10")
    assert "Girard" not in veil.read(str(tmp_path / "p.pptx"))


def test_a_damaged_or_hostile_office_file_is_refused(tmp_path):
    bad = tmp_path / "a.docx"
    bad.write_bytes(b"not a zip")
    with pytest.raises(files.Unreadable, match="cannot be read"):
        files.read(bad)
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("word/document.xml", '<!DOCTYPE x [<!ENTITY a "b">]><x/>')
    with pytest.raises(files.Unreadable, match="declarations"):
        files.read(bad)


def test_backslash_paths_find_masked_names(veil, tmp_path, monkeypatch):
    """On Windows a model answers with backslashes, whatever it was shown."""
    (tmp_path / "clients").mkdir()
    (tmp_path / "clients" / "contrat-dupuis.txt").write_text("Client : Hélène Dupuis.", "utf-8")
    monkeypatch.setattr(mcp_server, "WINDOWS", True)
    folder = veil.shown_path(tmp_path)
    assert "\\" not in folder
    listing = veil.list(folder.replace("/", "\\") + "\\clients").splitlines()
    assert listing == ["contrat-<PERSON_1>.txt"]
    shown = veil.read(f"{folder}/clients/{listing[0]}".replace("/", "\\"))
    assert "Dupuis" not in shown and "Client : <PERSON_1>" in shown

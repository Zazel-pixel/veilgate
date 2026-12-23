"""Terms listed by an administrator or a user, masked whatever detection thinks."""

from pathlib import Path

import pytest
from openpyxl import Workbook

from veilgate.config import Settings, make_detector
from veilgate.detect import Detector
from veilgate.dictionary import Dictionary, load
from veilgate.session import Session

ROOT = Path(__file__).resolve().parent.parent


def found(det: Detector, text: str) -> dict[str, str]:
    return {text[s.start : s.end]: s.entity for s in det.detect(text)}


def workbook(path: Path, rows: list[list[str]], note: bool = False) -> Path:
    book = Workbook()
    for row in rows:
        book.active.append(row)
    if note:
        book.create_sheet("Notes").append(["Ceci est une explication, pas un terme."])
    book.save(path)
    return path


def test_the_shipped_templates_load():
    for name in ("dictionnaire-modele.xlsx", "dictionnaire-modele.csv"):
        terms = {e.term for e in load(ROOT / "docs" / name)}
        assert {"Hélène Dupuis", "Rose", "Atelier Morvan"} <= terms
        assert not any("explication" in t or "type :" in t for t in terms)


def test_columns_by_kind_and_note_sheets(tmp_path):
    path = workbook(
        tmp_path / "d.xlsx",
        [["Prénom", "Nom", "Entreprise"], ["Yannick", "Le Gall", "Breizh Conseil"]],
        note=True,
    )
    kinds = {e.term: e.entity for e in load(path)}
    assert kinds == {"Yannick": "PERSON", "Le Gall": "PERSON", "Breizh Conseil": "ORGANIZATION"}


def test_csv_and_text_files(tmp_path):
    (tmp_path / "d.csv").write_text("valeur;type\nProjet Hermine;projet\n", encoding="utf-8")
    (tmp_path / "d.txt").write_text("Atelier Morvan\n\nKerlann\n", encoding="utf-8")
    assert [(e.term, e.entity) for e in load(tmp_path / "d.csv")] == [("Projet Hermine", "CUSTOM")]
    assert [e.term for e in load(tmp_path / "d.txt")] == ["Atelier Morvan", "Kerlann"]


@pytest.mark.parametrize(
    "text",
    ["Relance jean pierre dupuis", "Relance JeanPierre DUPUIS", "relance jean_pierre.dupuis"],
)
def test_missing_hyphen_capital_or_accent_still_masked(text):
    det = Detector(dictionary=Dictionary(load_terms("Jean-Pierre Dupuis")))
    assert any("dupuis" in v.lower() for v in found(det, text))


def load_terms(*terms: str, capitalized: bool = False):
    from veilgate.dictionary import Entry

    return [Entry(t, "PERSON", capitalized) for t in terms]


def test_capital_required_where_listed():
    det = Detector(dictionary=Dictionary(load_terms("Rose", capitalized=True)))
    assert found(det, "Rose a validé le devis.") == {"Rose": "PERSON"}
    assert found(det, "Une rose sur le bureau.") == {}


def test_companies_are_masked_although_off_by_default():
    from veilgate.dictionary import Entry

    det = Detector(dictionary=Dictionary([Entry("Atelier Morvan", "ORGANIZATION", False)]))
    assert found(det, "Facture de l'atelier morvan.") == {"atelier morvan": "ORGANIZATION"}


def test_a_listed_surname_widens_a_detected_name():
    det = Detector(dictionary=Dictionary(load_terms("Dupuis")))
    assert found(det, "Le dossier de Hélène Dupuis est complet.") == {"Hélène Dupuis": "PERSON"}


def test_listed_terms_round_trip_in_a_session():
    from veilgate.dictionary import Entry

    det = Detector(dictionary=Dictionary([Entry("Projet Hermine", "CUSTOM", False)]))
    veil = Session(det)
    assert veil.mask("Point sur le projet hermine.") == "Point sur le <PRIVATE_1>."
    # Restored as it was written in the text, which is what a file must keep.
    assert veil.unmask("Le <PRIVATE_1> avance.") == "Le projet hermine avance."


def test_user_dictionary_is_found_and_can_be_turned_off(tmp_path, monkeypatch):
    folder = tmp_path / "veilgate"
    folder.mkdir()
    (folder / "dictionnaire.txt").write_text("Kerlann\n", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("APPDATA", raising=False)
    det = make_detector(Settings.from_env())
    # A lowercase name has no capital to mark its end: masking "kerlann demain" whole is
    # the safe excess (trimming by grammar lost real names such as "valérie boyer").
    assert any("kerlann" in value for value in found(det, "Rendez-vous chez kerlann demain."))
    monkeypatch.setenv("VEILGATE_USER_DICTIONARY", "0")
    assert Settings.from_env().dictionaries == ()


def test_a_csv_saved_by_excel_on_windows_keeps_its_accents(tmp_path):
    path = tmp_path / "d.csv"
    path.write_bytes("Prénom;Nom\r\nHélène;Lefèvre\r\n".encode("cp1252"))
    assert {e.term for e in load(path)} >= {"Hélène", "Lefèvre"}

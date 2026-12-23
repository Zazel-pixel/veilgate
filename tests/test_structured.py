import pytest

from veilgate.structured import strip_title

from .test_detect import found


def test_csv_table_columns(detector):
    text = "nom;prénom;email\nDUPRÉ;Capucine;c.dupre@exemple.fr\nLEGROS;Claire;cl@exemple.fr"
    hits = found(detector, text)
    for value in ("DUPRÉ", "Capucine", "LEGROS", "Claire"):
        assert hits.get(value) == "PERSON"


def test_markdown_table_columns(detector):
    text = "| Client | Ville |\n|---|---|\n| Odile Faure | Lyon |\n| Yann Morvan | Brest |"
    hits = found(detector, text)
    assert hits.get("Odile Faure") == "PERSON"
    assert hits.get("Yann Morvan") == "PERSON"
    assert "Lyon" not in hits


def test_table_without_person_header_is_ignored(detector):
    assert found(detector, "| Produit | Prix |\n|---|---|\n| Stylo | 2,50 |") == {}


def test_labeled_field(detector):
    hits = found(detector, "Titulaire du compte : Guy Camus\nMontant : 120 €")
    assert hits.get("Guy Camus") == "PERSON"


def test_labeled_field_requires_a_name(detector):
    assert found(detector, "Nom : le client est absent.") == {}


def test_upper_surname_first(detector):
    hits = found(detector, "Dossier EL AMRANI Fatima : arrêt maladie.")
    assert hits.get("EL AMRANI Fatima") == "PERSON"


def test_acronyms_are_not_surnames(detector):
    assert found(detector, "Le fichier PDF Joint est prêt, voir la FAQ Client.") == {}


def test_titles_are_trimmed(detector):
    hits = found(detector, "Le Dr Paul Girard reçoit le mardi.")
    assert hits == {"Paul Girard": "PERSON"}


def test_strip_title():
    text = "Mme Claire Martin"
    assert strip_title(text, 0, len(text)) == 4
    assert strip_title("Le Dr", 0, 5) is None
    assert strip_title("Paul", 0, 4) == 0


@pytest.mark.parametrize(
    "text",
    [
        "Inscris-toi à France Travail avant lundi.",
        "Le contrat AXA France est renouvelé.",
        "Commande IKEA France livrée.",
        "Virement BNP Paribas reçu.",
        "URGENT Merci de répondre avant midi.",
    ],
)
def test_organizations_and_headings_are_not_people(detector, text):
    assert "PERSON" not in found(detector, text).values()

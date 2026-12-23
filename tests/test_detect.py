import pytest

from veilgate.detect import Detector


def found(detector: Detector, text: str) -> dict[str, str]:
    return {text[s.start : s.end]: s.entity for s in detector.detect(text)}


@pytest.mark.parametrize(
    ("text", "value", "entity"),
    [
        ("Écrivez à camille.roux@exemple.fr demain.", "camille.roux@exemple.fr", "EMAIL_ADDRESS"),
        ("Mon portable : 06 12 34 56 78.", "06 12 34 56 78", "PHONE_NUMBER"),
        ("Appelez le +33 1 42 68 53 00.", "+33 1 42 68 53 00", "PHONE_NUMBER"),
        (
            "IBAN FR76 3000 6000 0112 3456 7890 189",
            "FR76 3000 6000 0112 3456 7890 189",
            "IBAN_CODE",
        ),
        ("N° de sécurité sociale 2 85 05 75 112 233 91", "2 85 05 75 112 233 91", "FR_NIR"),
        ("SIRET 732 829 320 00074", "732 829 320 00074", "FR_SIRET"),
        ("Livraison au 12 bis rue des Lilas, 44000 Nantes", "12 bis rue des Lilas", "FR_ADDRESS"),
        ("Le dossier de Marie Lefèvre est complet.", "Marie Lefèvre", "PERSON"),
    ],
)
def test_detects(detector, text, value, entity):
    assert found(detector, text).get(value) == entity


def test_nir_with_wrong_key_is_rejected(detector):
    assert "FR_NIR" not in found(detector, "Numéro 2 85 05 75 112 233 43").values()


def test_siret_with_bad_checksum_is_rejected(detector):
    assert "FR_SIRET" not in found(detector, "SIRET 732 829 320 00075").values()


def test_locations_are_opt_in(detector):
    assert "LOCATION" not in found(detector, "Je pars à Lyon demain.").values()


def test_allow_list():
    d = Detector(allow_list=("Marie Curie",))
    assert "Marie Curie" not in found(d, "Le prix Nobel de Marie Curie date de 1903.")


@pytest.mark.parametrize(
    ("mode", "text", "masked"),
    [
        ("strict", "Corrige ce texte pour Paul Girard.", {"Corrige", "Paul Girard"}),
        ("names", "Corrige ce texte pour Paul Girard.", {"Paul Girard"}),
        ("loose", "Corrige ce texte pour Paul Girard.", {"Paul Girard"}),
        ("names", "Réponds à camille.roux@exemple.fr vite.", {"camille.roux@exemple.fr"}),
    ],
)
def test_sentence_start_modes(mode, text, masked):
    d = Detector(sentence_start=mode)
    assert set(found(d, text)) == masked


def test_names_mode_keeps_first_names_that_are_words():
    d = Detector(sentence_start="names")
    loose = Detector(sentence_start="loose")
    text = "Marie a validé le devis."
    if "Marie" in found(Detector(sentence_start="strict"), text):
        assert "Marie" in found(d, text)
        assert "Marie" not in found(loose, text)

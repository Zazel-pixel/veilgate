"""Technical text a protected session shows all day (logs, PowerShell output) must stay
readable. Every case comes from the first run on a real Windows computer."""

import pytest

from veilgate.detect import Detector


def found(detector, text):
    return [text[s.start : s.end] for s in detector.detect(text)]


@pytest.mark.parametrize(
    "text",
    [
        'uvicorn.access 127.0.0.1:65060 - "POST /veil/mask HTTP/1.1" 200',
        "The server listens on 0.0.0.0 and ::1",
        "recognizer: IpRecognizer\nrecognizer: LongCardRecognizer",
        "HasExited : False\nStartTime : 14:36",
        "$null = $false; Write-Host False",
        "Get-ChildItem C:\\Users\\Public",
        "Téléphone du support, appel mobile du 2026-12-01 14:41:08",
    ],
)
def test_technical_text_is_left_alone(detector, text):
    assert found(detector, text) == []


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("Appelle DeLuca demain", "DeLuca"),
        ("Appelle DeLuca et McDonald", "McDonald"),
        ("Il faut contacter JeanPierre", "JeanPierre"),
        ("Bonjour, je suis Anne-Sophie Martin.", "Anne-Sophie Martin"),
        ("Serveur du client : 192.168.1.24", "192.168.1.24"),
        ("Mon téléphone : 2012 12 12 34", "2012 12 12 34"),
    ],
)
def test_people_and_addresses_stay_masked(detector, text, value):
    assert value in found(detector, text)


def test_the_default_allow_list_knows_the_desktop_app():
    from veilgate.settings import DEFAULT_ALLOW

    assert found(Detector(allow_list=DEFAULT_ALLOW), "Ouvre Claude Desktop puis relance") == []


@pytest.mark.parametrize(
    "text", ["C:/Users/poste/Documents/contrat.txt", "C:\\Clients", "Le lecteur D: est plein."]
)
def test_a_drive_letter_is_not_a_person(detector, text):
    assert [
        s for s in detector.detect(text) if text[s.start : s.end] in ("C", "D", "C:", "D:")
    ] == []

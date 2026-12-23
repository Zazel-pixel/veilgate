"""Round 3: names, phone numbers and addresses outside French formats."""

import pytest

FOUND = [
    ("Merci Rasul d'avoir partagé ton passeport", "Rasul", "PERSON"),
    ("Cher Tanvi Suhira, j'ai besoin de vos conseils", "Tanvi Suhira", "PERSON"),
    ("Je vous remercie de votre réponse rapide, Shewa. Pouvez-vous", "Shewa", "PERSON"),
    ("Le directeur a désigné Amirtha Amalija comme nouveau", "Amirtha Amalija", "PERSON"),
    ("18:02 Kuganeswaran : 'Je suis nouveau", "Kuganeswaran", "PERSON"),
    ("[10:04] sam: 06 39 98 70 02", "sam", "PERSON"),
    ("le ticket: mme santos dit que", "santos", "PERSON"),
    ("Pierre et Rose sont déjà positionnés", "Rose", "PERSON"),
    ("Cordialement, Y. Benali", "Y. Benali", "PERSON"),
    ('{"nom": "DE LA ROCHE", "prenom": "Anne-Sophie"}', "Anne-Sophie", "PERSON"),
    ("notre numéro de téléphone est +41-09-053-5229. Pour plus", "+41-09-053-5229", "PHONE_NUMBER"),
    ("Pour joindre le service, appelez le 044 668 18 00.", "044 668 18 00", "PHONE_NUMBER"),
    ("joint au 0938 47021088.", "0938 47021088", "PHONE_NUMBER"),
    ("votre 5082511140592040 pour que", "5082511140592040", "CREDIT_CARD"),
    ("Bahnhofstrasse 12, 8001 Zürich", "Bahnhofstrasse 12", "FR_ADDRESS"),
    ("Via Roma 21, Milano", "Via Roma 21", "FR_ADDRESS"),
    ("joindre au Rue Beauvoisine 9.", "Rue Beauvoisine 9", "FR_ADDRESS"),
    ("Envoyez-le au 12 Grid Road, Leeds.", "12 Grid Road", "FR_ADDRESS"),
]

CLEAN = [
    "Je suis Français et je vis à Lyon.",
    "Merci Beaucoup pour tout",
    "Bonjour Madame, voici le dossier.",
    "Je suis Responsable des achats.",
    "Bonjour Paris !",
    "Merci Microsoft pour cette mise à jour.",
    "Merci Google Drive",
    "Les résultats sont prêts au 1 Allmisried, Kandersteg.",
    "Le budget est de 12 500 000 euros en 2024.",
    "Réunion le 12.03.2024 à 14:30, salle 2.",
    "Écris un SMS court pour annoncer la fermeture.",
    "Reformule ce mail pour qu'il soit plus court.",
    'Le champ nom: "rapport annuel" est vide.',
    "La Route du Rhum 2026 part de Saint-Malo.",
    "Cordialement, L'équipe RH",
]


@pytest.mark.parametrize(("text", "value", "entity"), FOUND)
def test_found(detector, text, value, entity):
    spans = {(text[s.start : s.end], s.entity) for s in detector.detect(text)}
    assert any(value in v and e == entity for v, e in spans), spans


@pytest.mark.parametrize("text", CLEAN)
def test_not_masked(detector, text):
    spans = [(text[s.start : s.end], s.entity) for s in detector.detect(text)]
    assert not [s for s in spans if s[1] in ("PERSON", "PHONE_NUMBER", "FR_ADDRESS")], spans

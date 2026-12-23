"""Generate a synthetic, labeled French evaluation set. Every value is fake.

    uv run python eval/generate.py            # writes eval/dataset.jsonl (seeded)

Each line: {"id", "kind", "origin", "text", "spans": [{"start", "end", "label", "origin"}]}.
`kind` is "pii" (documents with personal data) or "clean" (no personal data at all, used
to count false positives: instructions, cities, companies, dates, amounts, order numbers).
`origin` is set on PERSON spans only, to measure recall by name origin.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from faker import Faker

SEED = 20261130
N_PII = 400
N_HOLDOUT = 200
OUT = Path(__file__).with_name("dataset.jsonl")

rng = random.Random(SEED)
Faker.seed(SEED)
FR = Faker("fr_FR")
LOCALES = {
    "french": Faker("fr_FR"),
    "english": Faker("en_GB"),
    "german": Faker("de_DE"),
    "spanish": Faker("es_ES"),
    "portuguese": Faker("pt_PT"),
    "italian": Faker("it_IT"),
}
# Transliterated names common in France that Faker's fr_FR locale does not produce.
MAGHREB_FIRST = [
    "Yassine",
    "Karim",
    "Nadia",
    "Fatima",
    "Mehdi",
    "Samira",
    "Rachid",
    "Leïla",
    "Sofiane",
    "Amina",
    "Bilal",
    "Inès",
]
MAGHREB_LAST = [
    "Benali",
    "Haddad",
    "Bouzid",
    "El Amrani",
    "Mansouri",
    "Cherif",
    "Belkacem",
    "Ait Ahmed",
    "Zerrouki",
    "Saïdi",
]
WEST_AFRICA_FIRST = [
    "Mamadou",
    "Aïssatou",
    "Moussa",
    "Fatoumata",
    "Ousmane",
    "Awa",
    "Ibrahima",
    "Mariam",
]
WEST_AFRICA_LAST = ["Diallo", "Traoré", "Konaté", "Ndiaye", "Coulibaly", "Sow", "Camara", "Keïta"]
ASIA_FIRST = ["Thi Lan", "Minh", "Wei", "Mei", "Hoang", "Jun", "Linh", "Haruto"]
ASIA_LAST = ["Nguyen", "Tran", "Zhang", "Li", "Pham", "Chen", "Le", "Wang"]


def person() -> tuple[str, str]:
    origin = rng.choices(
        [
            "french",
            "english",
            "german",
            "spanish",
            "portuguese",
            "italian",
            "maghreb",
            "west_africa",
            "asia",
        ],
        weights=[40, 8, 6, 6, 6, 6, 12, 8, 8],
    )[0]
    if origin == "maghreb":
        return f"{rng.choice(MAGHREB_FIRST)} {rng.choice(MAGHREB_LAST)}", origin
    if origin == "west_africa":
        return f"{rng.choice(WEST_AFRICA_FIRST)} {rng.choice(WEST_AFRICA_LAST)}", origin
    if origin == "asia":
        return f"{rng.choice(ASIA_FIRST)} {rng.choice(ASIA_LAST)}", origin
    f = LOCALES[origin]
    return f"{f.first_name()} {f.last_name()}", origin


def email_for(name: str) -> str:
    import unicodedata

    base = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    parts = [p for p in base.replace("-", " ").split() if p]
    local = rng.choice([".".join(parts), parts[0][0] + parts[-1], "_".join(parts)])
    return f"{local}@{rng.choice(['gmail.com', 'orange.fr', 'free.fr', 'exemple.fr', 'societe.com', 'laposte.net'])}"


def phone() -> str:
    first = rng.choice(["6", "7", "1", "2", "3", "4", "5", "9"])
    d = [first] + [str(rng.randint(0, 9)) for _ in range(8)]
    pairs = ["0" + d[0]] + ["".join(d[i : i + 2]) for i in range(1, 9, 2)]
    style = rng.randrange(5)
    if style == 0:
        return " ".join(pairs)
    if style == 1:
        return "".join(pairs)
    if style == 2:
        return ".".join(pairs)
    if style == 3:
        return "+33 " + d[0] + " " + " ".join(pairs[1:])
    return "+33" + "".join(d)


def luhn_complete(prefix: str) -> str:
    for last in "0123456789":
        digits = prefix + last
        total = 0
        for i, ch in enumerate(reversed(digits)):
            n = int(ch) * (2 if i % 2 else 1)
            total += n - 9 if n > 9 else n
        if total % 10 == 0:
            return digits
    raise AssertionError


def siret() -> str:
    siren = luhn_complete("".join(str(rng.randint(0, 9)) for _ in range(8)))
    s = luhn_complete(siren + "".join(str(rng.randint(0, 9)) for _ in range(4)))
    return rng.choice([f"{s[:3]} {s[3:6]} {s[6:9]} {s[9:]}", s])


def nir() -> str:
    sex = rng.choice("12")
    yy = f"{rng.randint(40, 99):02d}"
    mm = f"{rng.randint(1, 12):02d}"
    dept = rng.choice([f"{rng.randint(1, 95):02d}".replace("20", "21"), "2A", "2B"])
    commune = f"{rng.randint(1, 999):03d}"
    order = f"{rng.randint(1, 999):03d}"
    body = sex + yy + mm + dept + commune + order
    key = 97 - int(body.replace("2A", "19").replace("2B", "18")) % 97
    spaced = f"{sex} {yy} {mm} {dept} {commune} {order} {key:02d}"
    return rng.choice([spaced, f"{body}{key:02d}"])


def iban() -> str:
    raw = FR.iban()
    return rng.choice([raw, " ".join(raw[i : i + 4] for i in range(0, len(raw), 4))])


WAYS = ["rue", "avenue", "boulevard", "allée", "chemin", "impasse", "place", "quai"]


def address() -> str:
    num = str(rng.randint(1, 180)) + rng.choice(["", "", "", " bis", " ter"])
    way = rng.choice(WAYS)
    name = rng.choice(
        [
            f"{rng.choice(['de la ', 'des ', 'du ', ''])}{rng.choice(['Paix', 'Lilas', 'Moulins', 'République', 'Gare', 'Tilleuls', 'Pont', 'Commerce'])}",
            FR.last_name(),
            f"{FR.first_name()} {FR.last_name()}",
        ]
    )
    return f"{num}{rng.choice(['', ','])} {way} {name}"


TEMPLATES = [
    "Bonjour,\n\nPouvez-vous relancer {PERSON} au sujet de sa facture ? Son adresse : {EMAIL}.\n\nMerci.",
    "Rédige un mail de réclamation pour {PERSON}, joignable au {PHONE}, qui habite {ADDRESS}, 69003 Lyon.",
    "Le client {PERSON} ({EMAIL}, {PHONE}) demande le remboursement sur l'IBAN {IBAN}.",
    "Note RH : {PERSON}, n° de sécurité sociale {NIR}, rejoint l'équipe le 3 mars.",
    "Fournisseur : SIRET {SIRET}. Contact commercial : {PERSON}, tél. {PHONE}.",
    "Résume cet échange.\n\nDe : {PERSON} <{EMAIL}>\nObjet : retard de livraison\nJe n'ai toujours rien reçu au {ADDRESS}.",
    "Traduis en anglais : « {PERSON} confirme sa présence à la réunion de jeudi. »",
    "Corrige les fautes : {PERSON} a contacter le service client au {PHONE} hier soir.",
    "Peux-tu vérifier ce RIB ? Titulaire : {PERSON}. IBAN : {IBAN}.",
    "Compte rendu : {PERSON} et {PERSON} ont validé le budget. Envoyer la synthèse à {EMAIL}.",
    "Mon numéro de sécu est {NIR}, ma mutuelle demande une copie, que dois-je envoyer ?",
    "Lettre de résiliation pour {PERSON}, {ADDRESS}, 33000 Bordeaux. Contrat n° 48213.",
    "{PERSON} m'a transmis son CV, contact : {EMAIL} ou {PHONE}. Prépare des questions d'entretien.",
    "Facture à émettre pour l'entreprise SIRET {SIRET}, à l'attention de {PERSON}.",
    "Écris un message d'anniversaire pour {PERSON} de la part de toute l'équipe.",
    "Je suis {PERSON}, je vous écris depuis {EMAIL} pour signaler un problème de connexion.",
    "Ticket #5521 : l'utilisateur {EMAIL} ne reçoit plus les SMS au {PHONE}.",
    "Prépare une attestation de domicile pour {PERSON}, demeurant {ADDRESS}, 75011 Paris.",
    "Virement de 1 250 € reçu de {PERSON} (IBAN {IBAN}) le 12/10.",
    "Merci de mettre à jour la fiche : {PERSON}, {ADDRESS}, tél {PHONE}, mail {EMAIL}.",
]

CLEAN = [
    "Corrige ce texte et rends-le plus formel.",
    "Réponds poliment au client en proposant un geste commercial de 10 %.",
    "Traduis ce paragraphe en espagnol en gardant le ton.",
    "Résume le rapport trimestriel en cinq points.",
    "Écris une offre d'emploi pour un développeur Python à Lyon, télétravail possible.",
    "Rédige un post LinkedIn sur notre nouveau partenariat avec Airbus.",
    "Compare les offres de Free, Orange et SFR pour une PME de 20 salariés.",
    "Explique la différence entre un SIRET et un SIREN.",
    "La commande n° 2024-118345 doit partir de Bordeaux avant le 15 novembre.",
    "Prépare l'ordre du jour de la réunion de lundi à 14 h à Nantes.",
    "Vérifie ce calcul : 12 450 € HT, TVA 20 %, soit 14 940 € TTC.",
    "Envoie un rappel à toute l'équipe pour le séminaire de Marseille.",
    "Relance le fournisseur sur le devis 4521 sans être agressif.",
    "Propose trois titres pour un article sur la cybersécurité dans les PME.",
    "Liste les étapes pour déclarer la TVA en ligne.",
    "Merci de reformuler cette phrase : le projet a pris du retard à cause de la météo.",
    "Bonjour, peux-tu m'aider à structurer ma présentation de demain ?",
    "Donne-moi un modèle de contrat de prestation simple.",
    "Analyse ces chiffres de vente : janvier 120, février 98, mars 143.",
    "Vérifie que le ticket 7781 a bien été fermé par le support.",
    # Organizations and headings that look like names (added in round 3).
    "Inscris-toi à France Travail avant lundi.",
    "Le vol Air France KLM est retardé de deux heures.",
    "Le contrat AXA France est renouvelé pour un an.",
    "Virement BNP Paribas reçu ce matin.",
    "Commande IKEA France livrée au dépôt.",
    "URGENT Merci de répondre avant midi.",
    "IMPORTANT Lire la note jointe avant la réunion.",
    "Le TGV Paris Lyon part à 8 h 04.",
    "Compare les offres de Crédit Agricole et Société Générale.",
    "Le salon Viva Technology ouvre ses portes en juin.",
]


# Held-out set: written before any measurement on it and never used for tuning.
# Different shapes from TEMPLATES on purpose: admin-style "SURNAME Firstname", titles,
# CSV rows, signatures, lowercase names, English sentences.
HOLDOUT_TEMPLATES = [
    "nom;prénom;email;tel\n{SURNAME_FIRST};{EMAIL};{PHONE}\nMets ce tableau au propre.",
    "Cordialement,\n\n{PERSON}\nResponsable des achats\n{PHONE} | {EMAIL}",
    "Mme {PERSON} et M. {PERSON} sont convoqués à l'entretien préalable du 4 avril.",
    "Can you draft a reply to {PERSON} ({EMAIL})? She asked about the invoice.",
    "Dossier {SURNAME_FIRST} : arrêt maladie, NIR {NIR}, employeur SIRET {SIRET}.",
    "j'ai eu {LOWER_PERSON} au téléphone, il rappelle demain au {PHONE}",
    "Le Dr {PERSON} reçoit au {ADDRESS}, 31000 Toulouse, le mardi.",
    "Destinataire du virement : {SURNAME_FIRST}, IBAN {IBAN}, montant 830 €.",
    "Peux-tu fusionner ces deux fiches ? « {PERSON}, {EMAIL} » et « {PERSON}, {PHONE} ».",
    "Objet : attestation\nJe soussigné {PERSON}, demeurant {ADDRESS}, certifie sur l'honneur…",
]
HOLDOUT_CLEAN = [
    "Reformule ce mail pour qu'il soit plus court.",
    "Écris une FAQ sur notre politique de retour (30 jours, remboursement sous 14 jours).",
    "Compare Paris et Lyon pour ouvrir un bureau de 15 personnes.",
    "Traduis : the meeting is moved to Thursday at 3 pm.",
    "Prépare un planning d'astreinte pour décembre, équipes A, B et C.",
    "Rends ce tableau lisible : produit;prix;stock / stylo;2,50;140 / cahier;3,90;75",
    "Quels documents faut-il pour immatriculer une SAS ?",
    "Calcule les intérêts de 15 000 € à 3,2 % sur 4 ans.",
    "Envoie la note de service à tous les collaborateurs du site de Lille.",
    "Ajoute une section « Risques » au plan de projet ci-dessous.",
]

# Holdout-2: written after round 1 and before the round-2 fixes, never tuned on.
HOLDOUT2_TEMPLATES = [
    "| Nom | Prénom | Téléphone |\n|---|---|---|\n| {SURNAME_FIRST_MD} | {PHONE} |\nTrie par nom.",
    "Nom : {SURNAME}\nPrénom : {FIRST}\nCourriel : {EMAIL}\nMerci de créer le compte.",
    'Corrige ce JSON : {{"client": "{PERSON}", "mail": "{EMAIL}", "tel": "{PHONE}"}}',
    "[10:42] {PERSON} : tu peux appeler le {PHONE} ?\n[10:43] Moi : oui je m'en occupe",
    "Bonjour Maître {PERSON}, je vous transmets le dossier de mon client.",
    "Liste des participants : {PERSON}, {PERSON}, {PERSON}.",
    "La facture est au nom de {PERSON}, chez {PERSON}, {ADDRESS}, 59000 Lille.",
    "Please summarise: {PERSON} called about account {IBAN} and left {PHONE}.",
    "Écris à {LOWER_PERSON} pour confirmer la livraison au {ADDRESS}, 13001 Marseille.",
    "Contact\t{SURNAME_FIRST_TAB}\t{EMAIL}\nFormate ça en fiche contact.",
]
HOLDOUT2_CLEAN = [
    "| Produit | Prix | Stock |\n|---|---|---|\n| Stylo | 2,50 | 140 |\nTrie par prix.",
    "Nom du projet : Phénix\nStatut : en cours\nRésume l'avancement.",
    'Corrige ce JSON : {"ville": "Lyon", "code": 69003, "actif": true}',
    "Liste des pays : France, Belgique, Suisse, Canada.",
    "Formule Excel pour additionner la colonne B si la colonne A vaut « Oui ».",
    "Rédige une charte télétravail de deux pages.",
    "Écris un SMS court pour annoncer la fermeture du magasin le 24 décembre.",
    "Classe ces dépenses : loyer 1 200, électricité 95, internet 30.",
    "Le comité Direction Générale se réunit jeudi.",
    "Explique le RGPD à un artisan en cinq phrases.",
]


def fill(template: str) -> dict:
    text, spans = "", []
    i = 0
    while i < len(template):
        j = template.find("{", i)
        if j == -1:
            text += template[i:].replace("}}", "}")
            break
        text += template[i:j].replace("}}", "}")
        if template.startswith("{{", j):  # literal brace, as in str.format
            text += "{"
            i = j + 2
            continue
        k = template.index("}", j)
        slot = template[j + 1 : k]
        origin = None
        if slot == "PERSON":
            value, origin = person()
        elif slot == "SURNAME_FIRST":
            name, origin = person()
            first, _, last = name.partition(" ")
            value = f"{last.upper()};{first}" if "nom;" in template else f"{last.upper()} {first}"
            slot = "PERSON"
            if ";" in value:
                # In the CSV template the two cells are separate values.
                last_v, first_v = value.split(";")
                spans.append(
                    {
                        "start": len(text),
                        "end": len(text) + len(last_v),
                        "label": "PERSON",
                        "origin": origin,
                    }
                )
                spans.append(
                    {
                        "start": len(text) + len(last_v) + 1,
                        "end": len(text) + len(value),
                        "label": "PERSON",
                        "origin": origin,
                    }
                )
                text += value
                i = k + 1
                continue
        elif slot in ("SURNAME", "FIRST"):
            # A form split over two fields: both halves of one fake person.
            if slot == "SURNAME":
                _pending_person[:] = list(person())
                value = _pending_person[0].split(" ", 1)[-1].upper()
            else:
                value = _pending_person[0].split(" ", 1)[0]
            origin, slot = _pending_person[1], "PERSON"
        elif slot in ("SURNAME_FIRST_MD", "SURNAME_FIRST_TAB"):
            name, origin = person()
            first, _, last = name.partition(" ")
            sep = " | " if slot.endswith("MD") else "\t"
            spans.append(
                {
                    "start": len(text),
                    "end": len(text) + len(last),
                    "label": "PERSON",
                    "origin": origin,
                }
            )
            text += last.upper() + sep
            spans.append(
                {
                    "start": len(text),
                    "end": len(text) + len(first),
                    "label": "PERSON",
                    "origin": origin,
                }
            )
            text += first
            i = k + 1
            continue
        elif slot == "LOWER_PERSON":
            name, origin = person()
            value, slot = name.lower(), "PERSON"
        else:
            value = {
                "EMAIL": lambda: email_for(person()[0]),
                "PHONE": phone,
                "IBAN": iban,
                "NIR": nir,
                "SIRET": siret,
                "ADDRESS": address,
            }[slot]()
        spans.append(
            {"start": len(text), "end": len(text) + len(value), "label": slot, "origin": origin}
        )
        text += value
        i = k + 1
    return {"text": text, "spans": spans}


_pending_person: list = []


def build(templates: list[str], clean: list[str], n: int) -> list[dict]:
    rows = []
    for i in range(n):
        rows.append({"id": f"pii-{i:04d}", "kind": "pii", **fill(rng.choice(templates))})
    for i, text in enumerate(clean):
        rows.append({"id": f"clean-{i:04d}", "kind": "clean", "text": text, "spans": []})
    return rows


def write(rows: list[dict], path: Path) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(rows)} documents -> {path}")


def main() -> None:
    write(build(TEMPLATES, CLEAN, N_PII), OUT)
    write(build(HOLDOUT_TEMPLATES, HOLDOUT_CLEAN, N_HOLDOUT), OUT.with_name("holdout.jsonl"))
    write(build(HOLDOUT2_TEMPLATES, HOLDOUT2_CLEAN, N_HOLDOUT), OUT.with_name("holdout2.jsonl"))


if __name__ == "__main__":
    main()

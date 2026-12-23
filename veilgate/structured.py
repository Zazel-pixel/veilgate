"""Recognizers for personal data that has lost its sentence context.

Statistical NER reads sentences. Users also paste tables, form fields and administrative
listings, where "DUPRÉ;Capucine" or "Titulaire : ZHANG Haruto" carries no grammar for the
model to work with. These recognizers use the structure instead.
"""

from __future__ import annotations

import re
import unicodedata

from presidio_analyzer import EntityRecognizer, RecognizerResult

LANG = "fr"


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


NAME_HEADERS = {
    "nom",
    "prenom",
    "nom de famille",
    "nom complet",
    "nom prenom",
    "prenom nom",
    "name",
    "first name",
    "firstname",
    "last name",
    "lastname",
    "surname",
    "full name",
    "titulaire",
    "client",
    "contact",
    "destinataire",
    "beneficiaire",
    "salarie",
    "employe",
    "collaborateur",
    "patient",
    "eleve",
    "participant",
    "interlocuteur",
    "responsable",
    "auteur",
}

ADDRESS_HEADERS = {"adresse", "address", "domicile", "adresse postale", "rue"}

FIELD_LABELS = (
    "nom",
    "prénom",
    "prenom",
    "nom de famille",
    "titulaire",
    "titulaire du compte",
    "destinataire",
    "destinataire du virement",
    "bénéficiaire",
    "beneficiaire",
    "client",
    "cliente",
    "contact",
    "patient",
    "patiente",
    "salarié",
    "salariée",
    "employé",
    "employée",
    "demandeur",
    "demandeuse",
    "signataire",
    "expéditeur",
    "de",
    "à",
    "from",
    "to",
    "name",
)

PARTICLE = r"(?:de|du|des|van|von|da|di|le|la|el|ben)"

TITLES = re.compile(
    r"^(?:(?:le|la|les|du|de|des|au)\s+)?"
    r"(?:m\.|mr\.?|mme|mlle|madame|monsieur|mademoiselle|dr\.?|docteur|pr\.?|professeur"
    r"|me|maître|maitre)\s+",
    re.IGNORECASE,
)


class TableRecognizer(EntityRecognizer):
    """Delimited tables (CSV, TSV, Markdown) whose header names a person or address column.

    Every cell under such a header is personal data, whatever it looks like.
    """

    DELIMS = (";", "\t", "|", ",")

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["PERSON", "FR_ADDRESS"], supported_language=LANG, name="Table"
        )

    def load(self) -> None:
        pass

    def analyze(self, text, entities, nlp_artifacts=None):
        results: list[RecognizerResult] = []
        lines = []
        pos = 0
        for line in text.split("\n"):
            lines.append((pos, line))
            pos += len(line) + 1
        i = 0
        while i < len(lines):
            consumed = self._table_at(lines, i, results)
            i += max(consumed, 1)
        return [r for r in results if r.entity_type in entities]

    def _cells(self, line: str, delim: str) -> list[tuple[int, int]]:
        """(start, end) of each trimmed cell inside `line`."""
        spans, start = [], 0
        body = line
        if delim == "|":
            body = line.strip()
            lead = len(line) - len(line.lstrip())
            if body.startswith("|"):
                body, lead = body[1:], lead + 1
            if body.endswith("|"):
                body = body[:-1]
            start = lead
            line = " " * lead + body
        for part in body.split(delim):
            end = start + len(part)
            ls = len(part) - len(part.lstrip())
            rs = len(part) - len(part.rstrip())
            spans.append((start + ls, end - rs))
            start = end + 1
        return spans

    def _table_at(self, lines, i: int, results: list[RecognizerResult]) -> int:
        hpos, header = lines[i]
        for delim in self.DELIMS:
            if header.count(delim) < 1:
                continue
            hcells = self._cells(header, delim)
            names = [_norm(header[a:b]) for a, b in hcells]
            if any(len(n.split()) > 4 for n in names):
                continue  # a sentence with commas, not a header row
            kinds = {}
            for col, name in enumerate(names):
                if name in NAME_HEADERS:
                    kinds[col] = "PERSON"
                elif name in ADDRESS_HEADERS:
                    kinds[col] = "FR_ADDRESS"
            if not kinds:
                continue
            j = i + 1
            while j < len(lines):
                lpos, line = lines[j]
                if not line.strip() or line.count(delim) < len(hcells) - 1 - (delim == "|"):
                    break
                if delim == "|" and re.fullmatch(r"[\s|:\-]+", line):
                    j += 1
                    continue
                for col, (a, b) in enumerate(self._cells(line, delim)):
                    if col in kinds and b > a:
                        results.append(RecognizerResult(kinds[col], lpos + a, lpos + b, 0.95))
                j += 1
            if j > i + 1:
                return j - i
        return 1


class FieldLabelRecognizer(EntityRecognizer):
    """`Label : value` lines where the label names a person ("Titulaire : Guy Camus")."""

    def __init__(self) -> None:
        super().__init__(supported_entities=["PERSON"], supported_language=LANG, name="Field")
        labels = "|".join(sorted((re.escape(x) for x in FIELD_LABELS), key=len, reverse=True))
        word = r"[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’-]+"
        self.pattern = re.compile(
            rf"(?:^|(?<=[\n.;!?]))[ \t]*(?i:{labels})(?:[ \t]+[a-zà-öø-ÿ]+){{0,2}}[ \t]*:[ \t]*"
            rf"(?P<value>{word}(?:[ \t]+(?:{PARTICLE}[ \t]+)?{word}){{0,3}})",
            re.MULTILINE,
        )

    def load(self) -> None:
        pass

    def analyze(self, text, entities, nlp_artifacts=None):
        out = []
        for m in self.pattern.finditer(text):
            value = m.group("value")
            if "@" in value or any(ch.isdigit() for ch in value):
                continue
            out.append(RecognizerResult("PERSON", m.start("value"), m.end("value"), 0.8))
        return out


class UpperSurnameRecognizer(EntityRecognizer):
    """The French administrative order `SURNAME Firstname` ("EL AMRANI Fatima")."""

    NOT_SURNAMES = frozenset(
        [
            "IBAN",
            "SIRET",
            "SIREN",
            "RIB",
            "CV",
            "PDF",
            "RH",
            "TVA",
            "SAS",
            "SARL",
            "SASU",
            "EURL",
            "SA",
            "NIR",
            "URSSAF",
            "CAF",
            "CPAM",
            "EDF",
            "SNCF",
            "RGPD",
            "CNIL",
            "OK",
            "HT",
            "TTC",
            "FAQ",
            "IT",
            "API",
            "URL",
            "SMS",
            "PS",
            "NB",
            "CEO",
            "CTO",
            "DRH",
            "DSI",
            "DAF",
            "PME",
            "TPE",
            "UE",
            "USA",
            "FR",
            "BTS",
            "DUT",
            "BAC",
            "MBA",
            "PJ",
            "RDV",
            "AR",
            "URGENT",
            "IMPORTANT",
            "ATTENTION",
            "RAPPEL",
            "INFO",
            "NOTE",
            "TODO",
        ]
    )

    def __init__(self, first_names) -> None:
        super().__init__(supported_entities=["PERSON"], supported_language=LANG, name="Upper")
        self.first_names = first_names
        self.pattern = re.compile(
            r"(?<!\w)(?P<last>[A-ZÀ-ÖØ-Ý]{2,}(?:[ '’-][A-ZÀ-ÖØ-Ý]{2,}){0,2})"
            r"[ \t]+(?P<first>[A-ZÀ-ÖØ-Ý][a-zà-öø-ÿ]+(?:-[A-ZÀ-ÖØ-Ý][a-zà-öø-ÿ]+)?)(?!\w)"
        )

    def load(self) -> None:
        pass

    def analyze(self, text, entities, nlp_artifacts=None):
        out = []
        names = self.first_names()
        for m in self.pattern.finditer(text):
            words = re.split(r"[ '’-]", m.group("last"))
            if any(w in self.NOT_SURNAMES for w in words):
                continue
            first = m.group("first").casefold()
            # An unknown "first name" after a word in capitals is usually a heading or a
            # brand ("URGENT Merci", "BNP Paribas"). Labeled fields and tables cover the
            # SURNAME Firstname cases with unknown first names.
            if first in names or first.split("-")[0] in names:
                out.append(RecognizerResult("PERSON", m.start(), m.end(), 0.85))
        return out


def strip_title(text: str, start: int, end: int) -> int | None:
    """New start of a PERSON span once a leading title ("Le Dr", "Mme") is removed,
    or None when the span is nothing but a title."""
    m = TITLES.match(text[start:end] + " ")
    if not m:
        return start
    if m.end() >= end - start:
        return None
    return start + m.end()

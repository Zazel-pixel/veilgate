"""Names the statistical NER misses: rare names from any origin, found by their context.

The French spaCy model knows French names in French sentences. It misses a name like
"Refadije Fatuse Alamad" or "Shewa" in a short sentence. Two signals find them:

- a **cue** right before the name: a greeting ("Bonjour X", "Merci X"), an introduction
  ("je m'appelle X"), a relation or a title ("ma mère X", "Mme X"), a chat speaker
  ("10:42 X :"), or a vocative closing a sentence (", X.");
- a **rare word**: a capitalized word the language model has no vector for, that is, a
  word too rare to be ordinary French, or a known French first name.

A cue alone is not enough ("Bonjour Madame", "Merci Google"), and neither is a rare word
alone (a Swiss village). Without a cue, only a run of two or more capitalized words with
at least one rare word counts ("désigné Amirtha Amalija comme"), unless the language model
says the run is a place or an organisation.
"""

from __future__ import annotations

import re

from presidio_analyzer import EntityRecognizer, RecognizerResult

LANG = "fr"
TIME = r"\[?\d{1,2}[:h]\d{2}(?::\d{2})?(?:[ \t]?[AP]M)?\]?"
WORD = r"[^\W\d_][^\W\d_'’]*(?:['’-][^\W\d_]+)*"
PARTICLES = frozenset({"de", "del", "van", "von", "da", "di", "el", "al", "ben", "bin", "le", "la"})
WORDS = re.compile(WORD)

GREETING = (
    r"bonjour|bonsoir|salut|coucou|hello|hi|hey|merci|cher|chère|cher\(e\)|chèr\(e\)"
    r"|bienvenue|bravo|félicitations|désolée?|pardon|bien sûr|s'il vous plaît|excusez-moi"
)
CLOSING = (
    r"cordialement|bien cordialement|amicalement|bises|bisous|bien à vous|à bientôt"
    r"|sincèrement|salutations|regards|best|thanks|signature"
)
INTRO = (
    r"je suis|je m'appelle|je m’appelle|mon nom est|mon prénom est|moi c'est|s'appelle"
    r"|s’appelle|nommée?|prénommée?|surnommée?|signé|signée"
)
RELATION = (
    r"mère|père|grand-père|grand-mère|grand-oncle|grand-tante|fils|fille|frère|sœur|soeur"
    r"|épouse|époux|mari|femme|oncle|tante|cousin|cousine|neveu|nièce|beau-père|belle-mère"
    r"|collègue|amie?|voisine?|patiente?|cliente?|élève|étudiante?|employée?|stagiaire"
    r"|candidate?|locataire|propriétaire|titulaire|destinataire|expéditeur|expéditrice"
    r"|m\.|mme|mlle|mtre|me|dr|pr|docteur|maître|monsieur|madame|mademoiselle|professeur"
    r"|maire|mairesse|sieur|dame"
)
CUE = re.compile(
    rf"(?:\b(?:{GREETING}|{CLOSING})\b[ \t]*[,!]?|\b(?:{INTRO})\b"
    rf"|\b(?:{RELATION})(?:\b|(?<=\.)))[ \t\n]+",
    re.IGNORECASE,
)
SPEAKER = re.compile(
    rf"^[ \t]*(?:\[?\d{{1,2}}[:h]\d{{2}}(?::\d{{2}})?\]?[ \t]+)?({WORD}(?: {WORD})?)[ \t]*:", re.M
)
# ", Shewa." closing a sentence, after a lowercase word ("1 Allmisried, Kandersteg." is
# a place in an address, not someone spoken to).
VOCATIVE = re.compile(rf"(?:^|[\s(])[a-zà-ÿ][\w'’-]*,[ \t]+({WORD})[ \t]*[.!?]", re.M)

STOP = frozenset(
    """
    madame monsieur mademoiselle mesdames messieurs maître docteur professeur tous toutes
    tout toute chers chères cher chère client cliente clients clientes équipe équipes merci
    bonjour bonsoir bonne bon beaucoup encore vous toi nous les la le mon ma mes votre vos
    ton ta tes notre nos ce cette ces il elle ils elles on je monde collègue collègues ami
    amie amis amies famille service support direction rh madame-monsieur objet note date
    nom prénom adresse remarque total réponse question statut sujet référence important
    urgent rappel suite résumé contexte exemple oui non ok
    """.split()  # noqa: SIM905
)
PLACE_OR_ORG = frozenset({"LOC", "ORG", "GPE", "FAC"})
INITIAL = re.compile(r"[A-ZÀ-ÖØ-Þ]\.(?= )")
# A chat line "[10:04] sam:" or "10:04 sam :": a lowercase speaker counts when it is a
# known first name.
CHAT_SPEAKER = re.compile(rf"^[ \t]*{TIME}[ \t]+([a-zà-ÿ][\w-]*)[ \t]*:", re.M)
# "mme santos", "monsieur leblanc": a title then a lowercase word.
TITLE_LOWER = re.compile(
    r"\b(?:m\.|mr|mme|mlle|mrs|ms|dr|madame|monsieur|mademoiselle)[ \t]+([a-zà-ÿ][\w'’-]+)",
    re.IGNORECASE,
)
# "Pierre et Rose", "Inès, Paul et Fatou": capitalized first names side by side.
PAIR = re.compile(rf"({WORD})(?:,[ \t]+|[ \t]+(?:et|ou|and)[ \t]+)({WORD})")
# {"prenom": "Anne-Sophie"}, firstName: "Amélie", nom = 'Brun'
NAME_FIELD = re.compile(
    r"[\"']?(?:nom|prenom|prénom|nom_de_famille|name|first_?name|last_?name|given_?name"
    r"|family_?name|surname|full_?name|client|titulaire|employe|employé|contact)[\"']?"
    r"[ \t]*[:=][ \t]*[\"']([^\"'\n]{2,60})[\"']",
    re.IGNORECASE,
)


class RareNameRecognizer(EntityRecognizer):
    def __init__(self, first_names) -> None:
        super().__init__(supported_entities=["PERSON"], supported_language=LANG, name="RareName")
        self._first_names = first_names

    def load(self) -> None:
        pass

    def _words(self, doc, start: int, end: int) -> list:
        span = doc.char_span(start, end, alignment_mode="expand")
        return [t for t in span if t.text[:1].isalpha()] if span is not None else []

    def _rare(self, token) -> bool:
        low = token.text.casefold()
        if low in STOP:
            return False
        return not token.vocab.has_vector(low) or low.split("-")[0] in self._first_names()

    def _name(self, doc, text: str, start: int, cue: bool) -> tuple[int, int] | None:
        """The capitalized name starting at `start` (up to four words, particles allowed
        between them), or None if it does not look like one."""
        words: list[re.Match] = []
        pos = start
        while len(words) < 4:
            initial = INITIAL.match(text, pos)
            if initial:  # "Y. Benali", "R. Lambert"
                words.append(initial)
                pos = initial.end() + 1
                continue
            m = WORDS.match(text, pos)
            if not m:
                break
            word = m.group()
            if not word[:1].isupper():
                nxt = WORDS.match(text, m.end() + 1) if text[m.end() : m.end() + 1] == " " else None
                if word in PARTICLES and words and nxt and nxt.group()[:1].isupper():
                    pos = m.end() + 1
                    continue
                break
            words.append(m)
            if text[m.end() : m.end() + 1] != " ":
                break
            pos = m.end() + 1
        if not words or any(w.group().casefold() in STOP for w in words):
            return None
        if all(INITIAL.fullmatch(w.group()) for w in words):
            return None
        stop = words[-1].end()
        tokens = self._words(doc, start, stop)
        if not tokens or any(t.pos_ in {"VERB", "AUX", "DET", "PRON", "ADP"} for t in tokens):
            return None
        if not any(self._rare(t) for t in tokens):
            return None
        known = [t for t in tokens if t.vocab.has_vector(t.text.casefold())]
        if any(t.ent_type_ in PLACE_OR_ORG for t in known):
            return None
        if not cue and len(words) < 2:
            return None
        if not cue and any(len(w.group()) > 1 and w.group().isupper() for w in words):
            return None  # capitals ("DOSSIER MARIE LEFÈVRE") are UpperSurnameRecognizer's
        return start, stop

    def analyze(self, text, entities, nlp_artifacts=None):
        doc = getattr(nlp_artifacts, "tokens", None)
        if doc is None:
            return []
        found: list[tuple[int, int, float]] = []
        for m in CUE.finditer(text):
            if (name := self._name(doc, text, m.end(), cue=True)) is not None:
                found.append((*name, 0.75))
        for regex in (SPEAKER, VOCATIVE):
            for m in regex.finditer(text):
                if (name := self._name(doc, text, m.start(1), cue=True)) is not None:
                    found.append((*name, 0.7))
        names = self._first_names()
        for regex in (CHAT_SPEAKER, TITLE_LOWER):
            for m in regex.finditer(text):
                word = m.group(1)
                if word.casefold() in STOP:
                    continue
                if regex is CHAT_SPEAKER and word.casefold() not in names:
                    continue
                found.append((m.start(1), m.end(1), 0.7))
        for m in PAIR.finditer(text):
            a, b = m.group(1), m.group(2)
            if (
                a[:1].isupper()
                and b[:1].isupper()
                and a.casefold() in names
                and b.casefold() in names
            ):
                found += [(m.start(1), m.end(1), 0.65), (m.start(2), m.end(2), 0.65)]
        for m in NAME_FIELD.finditer(text):
            value = m.group(1)
            words = value.split()
            if (
                words
                and all(w[:1].isupper() for w in words)
                and not any(c.isdigit() for c in value)
            ):
                found.append((m.start(1), m.end(1), 0.7))
        previous_end = -2
        for m in WORDS.finditer(text):
            # the first capitalized word of a run: no capitalized word just before it
            first = m.group()[:1].isupper() and m.start() != previous_end + 1
            if first and (name := self._name(doc, text, m.start(), cue=False)) is not None:
                found.append((*name, 0.6))
            if m.group()[:1].isupper():
                previous_end = m.end()
        return [RecognizerResult("PERSON", s, e, score) for s, e, score in found]

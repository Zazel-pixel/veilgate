"""PII detection for French text: spaCy NER plus validated pattern recognizers.

Everything here runs locally. No text leaves the process.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

from presidio_analyzer import (
    AnalyzerEngine,
    EntityRecognizer,
    Pattern,
    PatternRecognizer,
    RecognizerRegistry,
    RecognizerResult,
)
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_analyzer.predefined_recognizers import (
    CreditCardRecognizer,
    EmailRecognizer,
    IbanRecognizer,
    IpRecognizer,
    PhoneRecognizer,
    SpacyRecognizer,
)

from .names import RareNameRecognizer
from .settings import ALL_ENTITIES, DEFAULT_ENTITIES, SENTENCE_START_MODES  # noqa: F401
from .structured import (
    FieldLabelRecognizer,
    TableRecognizer,
    UpperSurnameRecognizer,
    strip_title,
)

LANG = "fr"


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    entity: str
    score: float


def _luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


class FrPhoneRecognizer(PhoneRecognizer):
    """Phone numbers parsed and validated by libphonenumber.

    Presidio's default score (0.4) assumes English context words; validated numbers are
    reliable enough to pass the default threshold on their own.
    """

    SCORE = 0.6
    CONTEXT = ["tél", "tel", "téléphone", "telephone", "portable", "mobile", "appeler", "joindre"]

    def analyze(self, text, entities, nlp_artifacts=None):
        # libphonenumber accepts short numbers (postal codes, ticket ids) for some regions.
        return [
            r
            for r in super().analyze(text, entities, nlp_artifacts)
            if sum(ch.isdigit() for ch in text[r.start : r.end]) >= 9
        ]


class FrPhonePatternRecognizer(PatternRecognizer):
    """French numbers by shape alone: libphonenumber rejects unassigned ranges, but a
    number written in a prompt is personal data whether or not the range is allocated."""

    PATTERN = r"(?<![\w+])(?:\+33\s?(?:\(0\)\s?)?|0033\s?|0)[1-9](?:[\s.-]?\d{2}){4}(?!\d)"

    def __init__(self) -> None:
        super().__init__(
            supported_entity="PHONE_NUMBER",
            supported_language=LANG,
            patterns=[Pattern("fr_phone", self.PATTERN, 0.9)],
        )


class IntlPhoneRecognizer(PatternRecognizer):
    """Numbers outside French formats: an international prefix (+41 79 123 45 67), an
    area code in brackets ((393) 887-0023), or grouped digits right after a word such as
    "téléphone" or "appeler". Validity is not checked: an invented or unassigned number
    written in a prompt is still someone's number to the reader."""

    def __init__(self) -> None:
        super().__init__(
            supported_entity="PHONE_NUMBER",
            supported_language=LANG,
            patterns=[
                Pattern("intl", r"(?<![\w+])\+\d{1,3}(?:[\s.\-/]?\(?\d{1,5}\)?){2,6}(?!\d)", 0.8),
                Pattern(
                    "area",
                    r"(?<![\w(])\(\d{2,4}\)[\s.\-]?\d{2,4}(?:[\s.\-]?\d{2,4}){1,2}(?!\d)",
                    0.7,
                ),
                # A national number written with a leading 0 or 00 and separators.
                Pattern(
                    "zero",
                    r"(?<![\w.+/-])00?\d{1,4}(?:[\s.\-]\d{2,8}){1,4}(?![\w-])",
                    0.6,
                ),
                Pattern("grouped", r"(?<![\w.+/-])\d{2,5}(?:[\s.\-]\d{2,5}){2,4}(?![\w-])", 0.3),
            ],
            context=[
                "téléphone",
                "tél",
                "tel",
                "numéro",
                "appeler",
                "appelez",
                "rappeler",
                "joindre",
                "contacter",
                "portable",
                "mobile",
                "fax",
                "sms",
                "texto",
                "whatsapp",
                "phone",
                "call",
            ],
        )

    def validate_result(self, pattern_text: str) -> bool | None:
        # None keeps the pattern's score (Presidio raises a True to full confidence);
        # False drops the match.
        digits = sum(c.isdigit() for c in pattern_text)
        low = 7 if pattern_text.startswith("+") else 8
        return None if low <= digits <= 15 else False


class LongCardRecognizer(PatternRecognizer):
    """13 to 19 digits written like a card number. Presidio's recognizer also requires a
    valid checksum; a mistyped or invented card number is still one to the reader."""

    def __init__(self) -> None:
        super().__init__(
            supported_entity="CREDIT_CARD",
            supported_language=LANG,
            patterns=[
                Pattern("card", r"(?<![\d-])\d{4}(?:[ -]?\d{4}){2}[ -]?\d{1,7}(?![\d-])", 0.6)
            ],
        )

    def validate_result(self, pattern_text: str) -> bool | None:
        return None if 13 <= sum(c.isdigit() for c in pattern_text) <= 19 else False


class ForeignAddressRecognizer(PatternRecognizer):
    """Street addresses in English, German, Italian, Spanish and Portuguese forms:
    "12 Grid Road", "Bahnhofstrasse 12", "Via Roma 21", "Calle Mayor, 3"."""

    CAP = r"[A-ZÀ-ÖØ-Þ][\w'’.-]*"
    EN = (
        r"Road|Rd|Street|St|Avenue|Ave|Lane|Ln|Drive|Way|Boulevard|Blvd|Court|Terrace"
        r"|Close|Crescent"
    )
    LATIN = r"Via|Viale|Piazza|Corso|Strada|Vicolo|Largo|Calle|Avenida|Plaza|Paseo|Rua|Travessa"
    GERMAN = r"strasse|straße|gasse|weg|platz|allee|ring|steig"

    def __init__(self) -> None:
        cap = self.CAP
        super().__init__(
            supported_entity="FR_ADDRESS",
            supported_language=LANG,
            patterns=[
                Pattern(
                    "en",
                    rf"(?<![:\d])\b\d{{1,5}}[a-z]?,?\s+(?:{cap}\s+){{1,3}}(?:{self.EN})\b\.?",
                    0.85,
                ),
                Pattern("en-bare", rf"\b(?:{cap}\s+){{1,2}}(?:Road|Street|Lane|Avenue)\b", 0.6),
                # Swiss and Belgian order: the street, then its number.
                Pattern(
                    "fr-after",
                    rf"\b(?:Rue|Route|Chemin|Avenue|Boulevard|Place|Allée|Impasse|Quai|Ruelle"
                    rf"|Sentier|Rte|Ch\.|Av\.)\s+(?:(?:de\s+la|de\s+l'|des|du|de|d')\s*)?"
                    rf"(?:{cap}\s*){{1,4}},?\s*\d{{1,3}}[a-z]?\b(?!\d)",
                    0.85,
                ),
                Pattern("de", rf"\b{cap}(?:{self.GERMAN})\s+\d{{1,4}}[a-z]?\b", 0.85),
                Pattern(
                    "latin", rf"\b(?:{self.LATIN})\s+(?:{cap}\s*){{1,4}},?\s*\d{{1,4}}\b", 0.85
                ),
            ],
            # Case matters here: "Court" is a street type, "court" is short.
            global_regex_flags=re.UNICODE,
        )


class FirstNameRecognizer(EntityRecognizer):
    """A known French first name (INSEE list) followed by a capitalized word.

    Catches names the statistical NER misses in terse contexts ("Titulaire : Guy Camus").
    """

    WORD = re.compile(r"[A-ZÀ-ÖØ-Ý][a-zà-öø-ÿ]+(?:-[A-ZÀ-ÖØ-Ý][a-zà-öø-ÿ]+)?")
    PARTICLES = ("de ", "du ", "des ", "van ", "von ", "da ", "di ", "le ", "la ", "el ", "ben ")

    def __init__(self) -> None:
        super().__init__(supported_entities=["PERSON"], supported_language=LANG, name="FirstName")

    def load(self) -> None:
        pass

    def analyze(self, text, entities, nlp_artifacts=None):
        names = first_names()
        out = []
        for m in self.WORD.finditer(text):
            word = m.group().casefold()
            if word not in names and word.split("-")[0] not in names:
                continue
            rest = text[m.end() :]
            gap = len(rest) - len(rest.lstrip(" "))
            if gap != 1:
                continue
            tail = rest[1:]
            offset = 1
            for particle in self.PARTICLES:
                if tail.startswith(particle):
                    tail, offset = tail[len(particle) :], offset + len(particle)
                    break
            nxt = re.match(r"[A-ZÀ-ÖØ-Ý][A-Za-zà-öø-ÿ'’-]+", tail)
            if not nxt:
                continue
            end = m.end() + offset + nxt.end()
            out.append(RecognizerResult("PERSON", m.start(), end, 0.7))
        return out


class FrNirRecognizer(PatternRecognizer):
    """French social security number (NIR), validated with its 2-digit key."""

    PATTERN = (
        r"\b[12]\s?\d{2}\s?(?:0[1-9]|1[0-2]|[2-9]\d)\s?(?:\d{2}|2[ABab])"
        r"\s?\d{3}\s?\d{3}\s?\d{2}\b"
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entity="FR_NIR",
            supported_language=LANG,
            patterns=[Pattern("nir", self.PATTERN, 0.5)],
            context=["sécurité sociale", "securite sociale", "nir", "insee", "ssn", "carte vitale"],
        )

    def validate_result(self, pattern_text: str) -> bool:
        raw = re.sub(r"\s", "", pattern_text).upper()
        body, key = raw[:13], raw[13:]
        body = body.replace("2A", "19").replace("2B", "18")
        if not body.isdigit() or not key.isdigit():
            return False
        return 97 - (int(body) % 97) == int(key)


class FrSiretRecognizer(PatternRecognizer):
    """SIRET (14 digits) and SIREN (9 digits), validated with the Luhn checksum."""

    def __init__(self) -> None:
        super().__init__(
            supported_entity="FR_SIRET",
            supported_language=LANG,
            patterns=[
                Pattern("siret", r"\b\d{3}\s?\d{3}\s?\d{3}\s?\d{5}\b", 0.4),
                Pattern("siren", r"\b\d{3}\s?\d{3}\s?\d{3}\b(?!\s?\d)", 0.2),
            ],
            context=["siret", "siren", "rcs", "entreprise", "société"],
        )

    def validate_result(self, pattern_text: str) -> bool:
        digits = re.sub(r"\s", "", pattern_text)
        return len(digits) in (9, 14) and _luhn_ok(digits)


class FrAddressRecognizer(PatternRecognizer):
    """Street addresses such as '12 bis rue des Lilas'."""

    WAYS = (
        r"rue|avenue|av\.|boulevard|bd|place|allée|allee|chemin|impasse|route|quai|cours"
        r"|square|passage|lieu-dit|résidence|residence"
    )
    PATTERN = (
        r"\b\d{1,4}(?:\s?(?:bis|ter|quater))?,?\s+(?:" + WAYS + r")\b"
        r"(?:\s+(?:de\s+la|de\s+l'|des|du|de|d'|la|le|les))?"
        r"(?:\s+[A-ZÀ-ÖØ-Ý][\w'’-]+){1,4}"
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entity="FR_ADDRESS",
            supported_language=LANG,
            patterns=[Pattern("street", self.PATTERN, 0.9)],
            global_regex_flags=re.IGNORECASE | re.UNICODE,
        )


@lru_cache(maxsize=4)
def build_analyzer(
    spacy_model: str = "fr_core_news_md",
    llm: str | None = None,
    llm_on_failure: str = "block",
    llm_url: str | None = None,
) -> AnalyzerEngine:
    provider = NlpEngineProvider(
        nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": LANG, "model_name": spacy_model}],
            "ner_model_configuration": {
                "model_to_presidio_entity_mapping": {
                    "PER": "PERSON",
                    "LOC": "LOCATION",
                    "ORG": "ORGANIZATION",
                },
                "labels_to_ignore": ["MISC"],
                "low_confidence_score_multiplier": 0.4,
                "low_score_entity_names": ["ORGANIZATION"],
            },
        }
    )
    registry = RecognizerRegistry(supported_languages=[LANG])
    for rec in (
        SpacyRecognizer(
            supported_language=LANG,
            supported_entities=["PERSON", "LOCATION", "ORGANIZATION"],
        ),
        EmailRecognizer(supported_language=LANG),
        IbanRecognizer(supported_language=LANG),
        CreditCardRecognizer(supported_language=LANG),
        IpRecognizer(supported_language=LANG),
        FrPhoneRecognizer(
            supported_language=LANG, supported_regions=("FR", "BE", "CH", "LU", "US", "GB")
        ),
        FrNirRecognizer(),
        FrSiretRecognizer(),
        FrAddressRecognizer(),
        FrPhonePatternRecognizer(),
        FirstNameRecognizer(),
        TableRecognizer(),
        FieldLabelRecognizer(),
        UpperSurnameRecognizer(first_names),
        RareNameRecognizer(first_names),
        IntlPhoneRecognizer(),
        LongCardRecognizer(),
        ForeignAddressRecognizer(),
    ):
        registry.add_recognizer(rec)
    if llm:
        from .llm import LlmRecognizer

        registry.add_recognizer(LlmRecognizer(llm, on_failure=llm_on_failure, url=llm_url))
    return AnalyzerEngine(
        nlp_engine=provider.create_engine(), registry=registry, supported_languages=[LANG]
    )


MAX_CHUNK = 20_000
"""Texts are analyzed in windows: spaCy refuses texts over 1,000,000 characters, and a
short window lets other requests take the model between two windows of a long one."""
CHUNK_OVERLAP = 400
"""Windows overlap so that a value straddling a boundary is seen whole in one of them."""
CACHE_SIZE = 4096


def _chunks(text: str, size: int = MAX_CHUNK, overlap: int = CHUNK_OVERLAP):
    """(offset, chunk) windows of at most `size` characters, cut at a paragraph, sentence
    or word boundary, each starting `overlap` characters before the previous one ended."""
    start = 0
    while len(text) - start > size:
        window = text[start : start + size]
        cut = -1
        for sep in ("\n", ". ", " "):
            cut = window.rfind(sep)
            if cut > size // 2:
                break
        cut = cut + 1 if cut > size // 2 else size
        yield start, window[:cut]
        nxt = start + cut - overlap
        space = text.find(" ", nxt, start + cut)  # begin on a word, not inside one
        start = space + 1 if space != -1 else nxt
    yield start, text[start:]


_PARTICLES = frozenset(
    [
        "de",
        "du",
        "des",
        "d'",
        "van",
        "von",
        "der",
        "da",
        "di",
        "le",
        "la",
        "el",
        "al",
        "ben",
        "bin",
        "ibn",
        "y",
    ]
)


def _trim_name(text: str, start: int, end: int) -> int:
    """End a statistical PERSON span at the first lowercase word that is not a name
    particle. French NER run on English text tags "Inès Belkacem called about the
    invoice" as one person."""
    first = text[start:end].lstrip()[:1]
    if not first.isupper():
        return end  # a name typed all in lowercase: nothing tells where it ends better
    pos = start
    for m in re.finditer(r"\S+", text[start:end]):
        word = m.group().strip(',.;:!?()«»"')
        if pos > start and word and word[0].islower() and word.casefold() not in _PARTICLES:
            break
        pos = start + m.end()
    return pos


_CONSTANTS = frozenset(["True", "False", "None", "Null", "NaN"])
_CMDLET = re.compile(
    r"(?:Add|Clear|ConvertFrom|ConvertTo|Copy|Export|ForEach|Format|Get|Import|Invoke|Measure"
    r"|Move|New|Out|Read|Remove|Restart|Select|Set|Sort|Start|Stop|Test|Where|Write)-[A-Z]"
)
_HUMPS = re.compile(r"[A-Z][a-z0-9]*")
_CODE_WORDS = frozenset(
    [
        "access",
        "app",
        "args",
        "array",
        "block",
        "bool",
        "byte",
        "call",
        "card",
        "check",
        "child",
        "class",
        "client",
        "code",
        "command",
        "config",
        "content",
        "count",
        "data",
        "date",
        "detector",
        "directory",
        "engine",
        "entry",
        "env",
        "error",
        "event",
        "exception",
        "exited",
        "factory",
        "false",
        "field",
        "file",
        "filter",
        "folder",
        "handler",
        "has",
        "hash",
        "header",
        "host",
        "http",
        "id",
        "index",
        "info",
        "input",
        "item",
        "json",
        "key",
        "length",
        "level",
        "line",
        "list",
        "load",
        "loader",
        "log",
        "manager",
        "map",
        "message",
        "mode",
        "model",
        "module",
        "name",
        "node",
        "number",
        "object",
        "output",
        "parser",
        "path",
        "pattern",
        "plugin",
        "policy",
        "port",
        "process",
        "program",
        "query",
        "reader",
        "recognizer",
        "registry",
        "request",
        "response",
        "result",
        "search",
        "server",
        "service",
        "session",
        "set",
        "settings",
        "size",
        "span",
        "start",
        "state",
        "status",
        "stop",
        "stream",
        "string",
        "system",
        "table",
        "task",
        "test",
        "text",
        "thread",
        "time",
        "token",
        "tool",
        "true",
        "type",
        "update",
        "url",
        "user",
        "value",
        "version",
        "view",
        "window",
        "worker",
        "write",
        "writer",
        "xml",
    ]
)
"""Words that make a run-together word (`ToolSearch`, `LongCardRecognizer`) an identifier.
Without one of them it stays masked: `JeanPierre` and `DeLuca` are people."""
_ISO_DATE = re.compile(r"(?:19|20)\d\d-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])(?!\d)")


_DRIVE = re.compile(r"(?<![\w])[A-Za-z]:(?=[\\/]|\s|$)")


def _is_technical(text: str, start: int, end: int, entity: str) -> bool:
    """A program's word, a local address or a date taken for personal data."""
    value = text[start:end]
    if entity == "PERSON":
        if value in _CONSTANTS or _CMDLET.match(text, start) or _DRIVE.match(text, start):
            return True
        humps = _HUMPS.findall(value)
        return (
            len(humps) >= 2
            and "".join(humps) == value
            and any(h.casefold() in _CODE_WORDS for h in humps)
        )
    if entity == "IP_ADDRESS":
        # The computer itself (127.0.0.1, ::1) or "any address" (0.0.0.0) names nobody.
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            return False
        return address.is_loopback or address.is_unspecified
    return entity == "PHONE_NUMBER" and _ISO_DATE.match(value) is not None


class Detector:
    def __init__(
        self,
        spacy_model: str = "fr_core_news_md",
        entities: tuple[str, ...] = DEFAULT_ENTITIES,
        score_threshold: float = 0.5,
        allow_list: tuple[str, ...] = (),
        sentence_start: str = "names",
        llm: str | None = None,
        cache_size: int = CACHE_SIZE,
        llm_on_failure: str = "block",
        dictionary=None,
        llm_url: str | None = None,
    ) -> None:
        if sentence_start not in SENTENCE_START_MODES:
            raise ValueError(f"sentence_start must be one of {SENTENCE_START_MODES}")
        self.analyzer = build_analyzer(spacy_model, llm, llm_on_failure, llm_url)
        self.sentence_start = sentence_start
        self.entities = list(entities)
        self.score_threshold = score_threshold
        self.allow = {a.casefold() for a in allow_list}
        self.dictionary = dictionary
        self._lock = threading.Lock()
        self._cache_lock = threading.Lock()
        self.cache_size = cache_size
        self._cache: OrderedDict[bytes, tuple[Span, ...]] = OrderedDict()

    def detect(self, text: str) -> list[Span]:
        """Spans of personal data in `text`.

        Results are cached by a SHA-256 of the text (unless `cache_size` is 0). The cache
        holds offsets and entity types only, never text or values. It matters because
        every request carries the whole conversation: without it, turn 60 re-analyzes the
        59 turns before it.
        """
        if not text.strip():
            return []
        key = hashlib.sha256(text.encode("utf-8", "surrogatepass")).digest()
        if self.cache_size:
            with self._cache_lock:
                cached = self._cache.get(key)
                if cached is not None:
                    self._cache.move_to_end(key)
                    return list(cached)
        spans: list[Span] = []
        for offset, chunk in _chunks(text):
            # spaCy pipelines are not documented as thread-safe. The lock is held for one
            # window at a time, so a long text does not stall every other request.
            with self._lock:
                found = self._detect_chunk(chunk)
            spans.extend(Span(s.start + offset, s.end + offset, s.entity, s.score) for s in found)
        spans = _resolve_overlaps(spans, text)
        if self.dictionary is not None:
            spans = _merge_dictionary(spans, self.dictionary.find(text))
        spans = [
            s
            for s in spans
            # Checked on the final, trimmed span: "Claude," must match "Claude".
            if text[s.start : s.end].casefold() not in self.allow
        ]
        if self.cache_size:
            with self._cache_lock:
                self._cache[key] = tuple(spans)
                while len(self._cache) > self.cache_size:
                    self._cache.popitem(last=False)
        return spans

    CANARY = "Écris à Paul Girard (paul.girard@exemple.fr, 06 12 34 56 78)."

    def health(self) -> dict[str, object]:
        """Run detection on a known sentence, bypassing the cache, and check the local
        model is reachable. Reports what is broken; never a bare "ok" on faith."""
        problems: list[str] = []
        try:
            with self._lock:
                found = {s.entity for s in self._detect_chunk(self.CANARY)}
        except Exception as exc:  # noqa: BLE001 - any failure here means unhealthy
            found, problems = set(), [f"detector error: {exc.__class__.__name__}"]
        for needed in ("PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER"):
            if needed in self.entities and needed not in found:
                problems.append(f"canary {needed} not detected")
        llm = next((r for r in self.analyzer.registry.recognizers if r.name == "LLM"), None)
        if llm is not None and not llm.reachable():
            problems.append("local model unreachable")
        return {
            "status": "ok" if not problems else "degraded",
            "problems": problems,
            "local_model": None if llm is None else {"failures": llm.failures},
        }

    def _detect_chunk(self, text: str) -> list[Span]:
        artifacts = self.analyzer.nlp_engine.process_text(text, LANG)
        results = self.analyzer.analyze(
            text=text,
            language=LANG,
            entities=self.entities,
            score_threshold=self.score_threshold,
            nlp_artifacts=artifacts,
        )
        spans = []
        for r in results:
            start = r.start
            if _is_technical(text, r.start, r.end, r.entity_type):
                continue
            if r.entity_type == "PERSON":
                start = strip_title(text, r.start, r.end)
                if start is None:
                    continue
                from_ner = (r.recognition_metadata or {}).get(
                    "recognizer_name"
                ) == "SpacyRecognizer"
                end = _trim_name(text, start, r.end) if from_ner else r.end
                if from_ner:
                    # A name does not run across lines, and a single lowercase word is
                    # noise ("modrun" from a path); lowercase full names are kept.
                    newline = text.find("\n", start, end)
                    end = newline if newline != -1 else end
                    words = text[start:end].split()
                    titled = start != r.start  # "mme santos": a title makes it a name
                    if not words or (len(words) == 1 and not words[0][0].isupper() and not titled):
                        continue
                    # "Objet :", "Client :": a single word opening a line before a colon
                    # is a field label, not a person (learned once, then masked
                    # everywhere). Mid-line ("Dossier IZAGUIRRE Benjamín :") it may be.
                    line_start = text.rfind("\n", 0, start) + 1
                    if (
                        len(words) == 1
                        and not text[line_start:start].strip()
                        and re.match(r"[ \t]*:", text[end : end + 4])
                    ):
                        continue
                if from_ner and self._is_capitalized_word(artifacts.tokens, start, end):
                    continue
                if _is_technical(text, start, end, "PERSON"):  # once cut to one line
                    continue
                spans.append(Span(start, end, r.entity_type, r.score))
                continue
            spans.append(Span(start, r.end, r.entity_type, r.score))
        return _resolve_overlaps(spans, text)

    _WORD_POS = frozenset({"VERB", "AUX", "ADV", "ADJ", "PRON", "DET", "ADP", "CCONJ", "SCONJ"})

    def _is_capitalized_word(self, doc, start: int, end: int) -> bool:
        """Decide whether a one-word PERSON opening a sentence is really an ordinary word.

        French NER tags capitalized sentence openers ("Corrige ce texte", "Réponds à...")
        as people, and spaCy alone cannot tell them from first names that are also words
        ("Marie", "Rose"). The trade-off is the administrator's call:

        - strict: never second-guess the NER. Most private, but instructions get masked.
        - names:  keep the span masked if it is a known French first name (INSEE list);
                  otherwise drop it if the word behaves like a verb or function word.
        - loose:  drop it whenever it behaves like a verb or function word, even if it
                  is also a first name. Most useful answers, leaks "Marie" in "Marie a dit".
        """
        if self.sentence_start == "strict":
            return False
        span = doc.char_span(start, end, alignment_mode="expand")
        if span is None or len(span) != 1 or not span[0].is_sent_start:
            return False
        word = span[0].text.casefold()
        if self.sentence_start == "names" and word in first_names():
            return False
        probe = self.analyzer.nlp_engine.nlp[LANG](f"{word} le texte .")
        return probe[0].pos_ in self._WORD_POS


AMBIGUOUS_FIRST_NAMES = frozenset(
    [
        "albanie",
        "alsace",
        "argentine",
        "fidji",
        "france",
        "hong",
        "israël",
        "kenya",
        "mali",
        "montserrat",
        "paris",
        "sahara",
        "saint",
        "sainte",
        "saint-martin",
        "wallis",
    ]
)
"""INSEE first names that, in business text, are almost always places or parts of company
names ("France Travail", "IKEA France", "TGV Paris"). Found by intersecting the INSEE list
with country, region and department names; real first names in that intersection
(Denis, Lucie, Martin, Pierre…) were kept."""


@lru_cache(maxsize=1)
def first_names() -> frozenset[str]:
    text = resources.files("veilgate").joinpath("data/fr_first_names.txt").read_text("utf-8")
    names = {
        line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")
    }
    return frozenset(names - AMBIGUOUS_FIRST_NAMES)


# On equal scores, specific French identifiers win over generic ones: a 14-digit SIRET
# also passes the credit card checksum.
PRIORITY = {"FR_ADDRESS": 3, "FR_NIR": 3, "FR_SIRET": 3, "IBAN_CODE": 2, "CREDIT_CARD": 0}


def _merge_dictionary(spans: list[Span], terms: list[tuple[int, int, str]]) -> list[Span]:
    """Add listed terms, kept whatever the entity settings say. A term overlapping a
    detected span widens it rather than replacing it: listing "Dupuis" must not leave
    "Hélène" visible in a detected "Hélène Dupuis"."""
    out = list(spans)
    for a, b, kind in sorted(terms, key=lambda t: t[1] - t[0], reverse=True):
        hits = [s for s in out if s.start < b and a < s.end]
        if not hits:
            out.append(Span(a, b, kind, 1.0))
            continue
        for s in hits:
            out.remove(s)
        main = max(hits, key=lambda s: s.end - s.start)
        out.append(
            Span(min(a, *(s.start for s in hits)), max(b, *(s.end for s in hits)), main.entity, 1.0)
        )
    return sorted(out, key=lambda s: s.start)


def _resolve_overlaps(spans: list[Span], text: str) -> list[Span]:
    """Keep the best non-overlapping spans: higher score first, then longer."""
    ranked = sorted(
        spans, key=lambda s: (-s.score, -PRIORITY.get(s.entity, 1), -(s.end - s.start), s.start)
    )
    kept: list[Span] = []
    for s in ranked:
        if all(s.end <= k.start or s.start >= k.end for k in kept):
            kept.append(_trim(s, text))
    return sorted((k for k in kept if k.end > k.start), key=lambda s: s.start)


def _trim(s: Span, text: str) -> Span:
    start, end = s.start, s.end
    while start < end and text[start] in " \t\n,.;:'\"«»()":
        start += 1
    while end > start and text[end - 1] in " \t\n,.;:'\"«»()":
        end -= 1
    return Span(start, end, s.entity, s.score)

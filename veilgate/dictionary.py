"""Terms an administrator or a user wants masked no matter what detection thinks.

A spreadsheet (.xlsx), a CSV or a plain text file, read by its column headers:

- a `valeur` column: one term per row, with an optional `type` column;
- otherwise, each column named after a kind of data (`prénom`, `nom`, `entreprise`,
  `email`, `téléphone`, `adresse`…) gives terms of that kind;
- an optional `majuscule` column (oui/non) requires a capital first letter for that row,
  for terms that are also ordinary words ("Rose", "Lune", "Martin").

Every term is matched in any case, with or without accents and separators (see
`fuzzy`), unless its row requires a capital. Terms are always masked, even entity types
that are off by default, such as company names: someone listed them on purpose.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from . import files, fuzzy

TYPES = {
    "prenom": "PERSON",
    "prenoms": "PERSON",
    "first name": "PERSON",
    "firstname": "PERSON",
    "nom": "PERSON",
    "nom de famille": "PERSON",
    "noms": "PERSON",
    "last name": "PERSON",
    "lastname": "PERSON",
    "surname": "PERSON",
    "personne": "PERSON",
    "person": "PERSON",
    "nom complet": "PERSON",
    "client": "PERSON",
    "salarie": "PERSON",
    "entreprise": "ORGANIZATION",
    "societe": "ORGANIZATION",
    "organisation": "ORGANIZATION",
    "organization": "ORGANIZATION",
    "company": "ORGANIZATION",
    "raison sociale": "ORGANIZATION",
    "marque": "ORGANIZATION",
    "projet": "CUSTOM",
    "project": "CUSTOM",
    "code": "CUSTOM",
    "email": "EMAIL_ADDRESS",
    "e-mail": "EMAIL_ADDRESS",
    "mail": "EMAIL_ADDRESS",
    "courriel": "EMAIL_ADDRESS",
    "telephone": "PHONE_NUMBER",
    "tel": "PHONE_NUMBER",
    "phone": "PHONE_NUMBER",
    "adresse": "FR_ADDRESS",
    "address": "FR_ADDRESS",
    "ville": "LOCATION",
    "lieu": "LOCATION",
    "autre": "CUSTOM",
    "other": "CUSTOM",
}
TERM_HEADERS = {"valeur", "value", "terme", "term", "a masquer", "texte"}
TYPE_HEADERS = {"type", "categorie", "category", "nature"}
CASE_HEADERS = {"majuscule", "majuscule requise", "casse", "capital", "case"}
YES = {"oui", "o", "yes", "y", "true", "vrai", "1", "x"}


@dataclass(frozen=True)
class Entry:
    term: str
    entity: str
    capitalized: bool


def _header(cell: object) -> str:
    return " ".join(fuzzy.strip_accents(str(cell or "")).casefold().replace("_", " ").split())


def _tables(path: Path) -> list[list[list[str]]]:
    """Each sheet (or the one CSV/text file) as its own table of rows."""
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook

        book = load_workbook(path, read_only=True, data_only=True)
        tables = [
            [
                ["" if c is None else str(c).strip() for c in row]
                for row in sheet.iter_rows(values_only=True)
            ]
            for sheet in book.worksheets
        ]
        book.close()
        return tables
    try:  # Excel's plain CSV export is not UTF-8 but the Windows code page
        text = files.decode(path.read_bytes()).text
    except files.Unreadable as exc:
        raise ValueError(f"{path.name}: {exc}") from exc
    if suffix in (".csv", ".tsv"):
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        return [[[c.strip() for c in row] for row in csv.reader(text.splitlines(), dialect)]]
    return [[["valeur"], *([line.strip()] for line in text.splitlines() if line.strip())]]


def _cell(row: list[str], i: int | None) -> str:
    return row[i] if i is not None and i < len(row) else ""


def load(path: Path, default_capitalized: bool = False) -> list[Entry]:
    entries: list[Entry] = []
    for table in _tables(path):
        entries.extend(_load_table(table, default_capitalized))
    return [e for e in entries if len(fuzzy.key(e.term)) >= 2]


def _load_table(table: list[list[str]], default_capitalized: bool) -> list[Entry]:
    """Terms of one sheet. A sheet whose first row names no known column (instructions,
    notes) gives nothing, rather than turning its sentences into terms."""
    rows = [r for r in table if any(r)]
    if not rows:
        return []
    headers = [_header(h) for h in rows[0]]
    case_col = next((i for i, h in enumerate(headers) if h in CASE_HEADERS), None)
    term_col = next((i for i, h in enumerate(headers) if h in TERM_HEADERS), None)
    type_col = next((i for i, h in enumerate(headers) if h in TYPE_HEADERS), None)
    if term_col is None and not any(h in TYPES for h in headers):
        return []
    entries: list[Entry] = []
    for row in rows[1:]:
        case = _cell(row, case_col)
        capitalized = _header(case) in YES if case else default_capitalized
        if term_col is not None:
            kind = TYPES.get(_header(_cell(row, type_col)), "CUSTOM")
            if _cell(row, term_col):
                entries.append(Entry(_cell(row, term_col), kind, capitalized))
            continue
        for i, h in enumerate(headers):
            if i in (case_col, type_col) or h not in TYPES or not _cell(row, i):
                continue
            entries.append(Entry(_cell(row, i), TYPES[h], capitalized))
    return entries


class Dictionary:
    """Compiled terms, matched as spans."""

    def __init__(self, entries: list[Entry]) -> None:
        self.entries = entries
        self._kind: dict[tuple[str, bool], str] = {}
        groups: dict[bool, list[str]] = {False: [], True: []}
        for e in sorted(entries, key=lambda e: len(e.term), reverse=True):
            k = (fuzzy.key(e.term), e.capitalized)
            if k in self._kind:
                continue
            self._kind[k] = e.entity
            groups[e.capitalized].append(fuzzy.pattern(e.term, e.capitalized))
        self._patterns = {
            cap: re.compile(r"(?<![^\W_])(?:" + "|".join(alts) + r")(?![^\W_])", re.IGNORECASE)
            for cap, alts in groups.items()
            if alts
        }

    def __len__(self) -> int:
        return len(self._kind)

    def find(self, text: str) -> list[tuple[int, int, str]]:
        """(start, end, entity) of every term in `text`."""
        found = []
        for cap, compiled in self._patterns.items():
            for m in compiled.finditer(text):
                entity = self._kind.get((fuzzy.key(m.group(0)), cap))
                if entity:
                    found.append((m.start(), m.end(), entity))
        return found

    @classmethod
    def from_files(cls, paths: list[Path], default_capitalized: bool = False) -> Dictionary:
        entries: list[Entry] = []
        for p in paths:
            entries.extend(load(p, default_capitalized))
        return cls(entries)

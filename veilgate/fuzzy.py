"""Matching a known name however it is typed: any case, with or without accents, with a
hyphen, a space, a dot, an underscore or nothing between its parts.

"Jean-Pierre Dupuis" matches "jean pierre dupuis", "JeanPierre DUPUIS", "jean_pierre.dupuis"
and "Jean-Pierre Dupuis" written without its accents. Optionally the first letter must be
a capital, for terms that are also ordinary words ("Rose", "Lune").
"""

from __future__ import annotations

import re
import unicodedata

SEPARATORS = r"[\s\-_.'’]"
_ACCENTS = {
    "a": "aàâäáãå",
    "e": "eéèêë",
    "i": "iîïíì",
    "o": "oôöóòõ",
    "u": "uùûüú",
    "c": "cç",
    "y": "yÿý",
    "n": "nñ",
}


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def key(text: str) -> str:
    """What two spellings of one name have in common: no case, accents or separators."""
    return re.sub(SEPARATORS, "", strip_accents(text).casefold())


def _char(c: str) -> str:
    base = strip_accents(c).lower()
    variants = _ACCENTS.get(base)
    if variants:
        return "[" + variants + variants.upper() + "]"
    return re.escape(c)


def pattern(term: str, capitalized: bool = False) -> str:
    """A regular expression for `term` in any of its spellings (compile with IGNORECASE).

    With `capitalized`, the first letter must be an uppercase one: case-insensitivity is
    switched off for that letter alone."""
    parts = [p for p in re.split(SEPARATORS + "+", term.strip()) if p]
    if not parts:
        return ""
    body = (SEPARATORS + "?").join("".join(_char(c) for c in p) for p in parts)
    if capitalized:
        first = parts[0][0]
        upper = strip_accents(first).upper()
        variants = _ACCENTS.get(upper.lower(), upper.lower()).upper()
        head = "(?-i:[" + variants + "])"
        rest = body[len(_char(first)) :]
        return head + rest
    return body

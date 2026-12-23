"""Restoring tokens in a streamed response, whatever the provider.

The upstream sends text in small deltas, so a token such as `<PERSON_1>` can arrive split
across two or more events. Each content block gets a buffer that holds back any trailing
fragment that could still become a token, and releases it once it is complete or proven
not to be one.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from .pseudonymize import TOKEN_LABEL, TOKEN_RE, URL_RE, Mapping

MAX_TOKEN_LEN = 24
MAX_URL_HOLD = 4096
HOLD_AFTER = re.compile(r"(?:\.[A-Za-z0-9-]?|@)?")
_SCHEMES = ("https://", "http://", "ftp://", "www.")
_PREFIXES = tuple(f"<{label}_" for label in set(TOKEN_LABEL.values()))


def _could_be_token(tail: str) -> bool:
    """True if `tail`, which starts with "<", may still grow into a token."""
    if ">" in tail or len(tail) > MAX_TOKEN_LEN:
        return False
    head, sep, digits = tail.upper().partition("_")
    if sep:
        return f"{head}_" in _PREFIXES and (digits == "" or digits.isdigit())
    return any(p.startswith(head) for p in _PREFIXES)


class Restorer:
    def __init__(self, mapping: Mapping, escape: Callable[[str], str] | None = None) -> None:
        self.mapping = mapping
        self.escape = escape
        self.pending = ""
        self.before = ""  # the end of what was already released, as context

    def _hold_from(self, text: str) -> int:
        """Index from which `text` must wait for more input."""
        cut = len(text)
        lt = text.rfind("<")
        if lt != -1 and _could_be_token(text[lt:]):
            cut = lt
        # A complete label at the very end may still turn out glued to a host name or an
        # email (`.evil.com`, `@x`): wait until the next characters settle it.
        last = next(reversed(list(TOKEN_RE.finditer(text))), None)
        if last is not None and HOLD_AFTER.fullmatch(text, last.end()):
            cut = min(cut, last.start())
        # A URL still being written: tokens in it must not be restored, and the stream
        # cannot know where it ends yet.
        for m in URL_RE.finditer(text):
            if m.end() == len(text) and len(text) - m.start() <= MAX_URL_HOLD:
                cut = min(cut, m.start())
        # A URL scheme cut mid-word ("htt" + "ps://…"): wait for the rest of it.
        tail = text[-8:].lower()
        for i in range(len(tail), 0, -1):
            piece = tail[-i:]
            if any(s.startswith(piece) for s in _SCHEMES) and (
                i == len(text) or not text[-i - 1].isalnum()
            ):
                cut = min(cut, len(text) - i)
                break
        return cut

    def _release(self, text: str) -> str:
        out = self.mapping.restore(text, self.escape, before=self.before)
        # Enough of what was released to see a URL a later label would sit in.
        self.before = (self.before + text)[-MAX_URL_HOLD:]
        return out

    def feed(self, chunk: str) -> str:
        text = self.pending + chunk
        cut = self._hold_from(text)
        self.pending = text[cut:]
        return self._release(text[:cut])

    def flush(self) -> str:
        text, self.pending = self.pending, ""
        return self._release(text)


def __getattr__(name: str) -> Any:
    """SSERestorer moved to veilgate.adapters.anthropic; importable from here for one
    release."""
    if name == "SSERestorer":
        from .adapters.anthropic import SSERestorer

        return SSERestorer
    raise AttributeError(name)

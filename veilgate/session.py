"""Session mode: one token table kept across calls, for integrations that mask and restore
in separate steps (a chat you paste into, an editor mod, a browser extension).

The proxy does not need this: each API request carries the whole conversation, so it
rebuilds the table every time and keeps nothing. Integrations that only see one message at
a time do need it, so that `Paul Girard` is `<PERSON_1>` in every message of a
conversation and the answer can be restored later.

A session lives in memory. With a journal (see journal.py), its table is also written,
encrypted, to the user's veilgate folder, so that it survives a restart. It is never
written in clear.
"""

from __future__ import annotations

import logging
import re
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable

from .detect import Detector
from .journal import Journal, JournalError
from .pseudonymize import TOKEN_RE, Mapping, canonical

log = logging.getLogger("veilgate.session")


class Session:
    """Mask and restore text, keeping tokens stable across calls.

    >>> veil = Session(Detector())
    >>> veil.mask("Écris à Paul Girard.")
    'Écris à <PERSON_1>.'
    >>> veil.unmask("Bonjour <PERSON_1>,")
    'Bonjour Paul Girard,'
    """

    def __init__(self, detector: Detector) -> None:
        self.detector = detector
        self.mapping = Mapping()
        self._lock = threading.Lock()
        self.generation = secrets.token_hex(8)
        """Identifies this table. A client that kept a generation the server no longer has
        is talking about labels from a lost table: it must be refused, never renumbered."""
        self.persist: Callable[[str, list], bool] | None = None
        """Writes new events durably before a masked text is returned (the journal)."""
        self._written = 0

    @classmethod
    def replay(cls, detector: Detector, generation: str, events: list) -> Session:
        """The table a journal describes. Raises JournalError if replaying gives any label
        other than the one recorded: a renumbered table could restore the wrong person."""
        session = cls(detector)
        session.generation = generation
        for event in events:
            if event[0] == "add":
                _, value, entity, token = event
                if session.mapping.add(value, entity) != token:
                    raise JournalError(f"replay gave another label than {token}")
            elif event[0] == "reserve":
                session.mapping.reserve(event[1])
            else:
                raise JournalError(f"unknown event {event[0]!r}")
        session._written = len(session.mapping.events)
        return session

    def _flush(self) -> None:
        """Called under the lock, before the masked text leaves. If the write fails, the
        journal stops for this session (and its file is removed by `persist`): after a
        restart the table is refused as lost, never rebuilt with fewer labels."""
        new = self.mapping.events[self._written :]
        if not new or self.persist is None:
            return
        try:
            ok = self.persist(self.generation, [list(e) for e in new])
        except Exception:  # noqa: BLE001 - a failed write must not lose the answer
            log.exception("journal write failed; this session is kept in memory only")
            ok = False
        if ok:
            self._written = len(self.mapping.events)
        else:
            self.persist = None

    def mask(self, text: str, keep: tuple[str, ...] = ()) -> str:
        """Mask `text`. Occurrences of the strings in `keep` are left exactly as they are:
        an integration passes the working directory, so that paths stay usable by tools
        whose permission checks read them before any restoration."""
        if not text:
            return text
        if keep:
            parts = re.split("(" + "|".join(re.escape(k) for k in keep if k) + ")", text)
            return "".join(p if i % 2 else self.mask(p) for i, p in enumerate(parts))
        spans = self.detector.detect(text)
        with self._lock:
            for m in TOKEN_RE.finditer(text):
                token = canonical(m["label"], m["number"])
                if token not in self.mapping.to_value:
                    # A token this session did not issue: never hand it out.
                    self.mapping.reserve(token)
            self.mapping.add_spans(text, spans)
            self._flush()
            return self.mapping.mask(text)

    def mask_aligned(self, text: str) -> tuple[str, list[tuple[int, int, int, int]]]:
        """Mask `text` and return the replacements' positions (see Mapping.mask_aligned)."""
        if not text:
            return text, []
        spans = self.detector.detect(text)
        with self._lock:
            self.mapping.add_spans(text, spans)
            self._flush()
            return self.mapping.mask_aligned(text)

    def unmask(self, text: str, escape: Callable[[str], str] | None = None) -> str:
        with self._lock:
            return self.mapping.restore(text, escape)

    def unknown_tokens(self, text: str) -> list[str]:
        """Labels in `text` this session never issued."""
        with self._lock:
            return sorted(
                {
                    t
                    for m in TOKEN_RE.finditer(text)
                    if (t := canonical(m["label"], m["number"])) not in self.mapping.to_value
                }
            )

    def count(self) -> int:
        with self._lock:
            return len(self.mapping.to_value)

    def tokens(self) -> dict[str, str]:
        """token -> real value, for an integration that restores on its own side."""
        with self._lock:
            return dict(self.mapping.to_value)


class SessionStore:
    """Sessions of the local API, by id, dropped after `ttl` seconds unused. With a
    journal, a session that is not in memory (after a restart, or pushed out by newer
    ones) is read back from its encrypted file."""

    def __init__(
        self,
        detector: Detector,
        ttl: float = 86400,
        max_sessions: int = 256,
        journal: Journal | None = None,
    ) -> None:
        self.detector = detector
        self.ttl = ttl
        self.max_sessions = max_sessions
        self.journal = journal
        self._sessions: OrderedDict[str, tuple[Session, float]] = OrderedDict()
        self._lock = threading.Lock()
        if journal is not None:
            journal.sweep(ttl)

    @staticmethod
    def new_id() -> str:
        return secrets.token_urlsafe(16)

    def _attach(self, session_id: str, session: Session) -> Session:
        journal = self.journal
        if journal is not None:

            def persist(generation: str, events: list) -> bool:
                try:
                    return journal.append(session_id, generation, events)
                except OSError:
                    journal.delete(session_id)
                    raise

            session.persist = persist
        return session

    def _restore(self, session_id: str) -> Session | None:
        if self.journal is None:
            return None
        try:
            found = self.journal.load(session_id)
            if found is None:
                return None
            return self._attach(session_id, Session.replay(self.detector, *found))
        except (JournalError, OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("journal of a session refused (%s); it is treated as lost", exc)
            self.journal.delete(session_id)
            return None

    def get(self, session_id: str, create: bool = True) -> Session | None:
        now = time.monotonic()
        with self._lock:
            for sid in [s for s, (_, used) in self._sessions.items() if now - used > self.ttl]:
                del self._sessions[sid]
                if self.journal is not None:
                    self.journal.delete(sid)
            entry = self._sessions.get(session_id)
            if entry is None:
                session = self._restore(session_id)
                if session is None:
                    if not create:
                        return None
                    session = self._attach(session_id, Session(self.detector))
                while len(self._sessions) >= self.max_sessions:
                    self._sessions.popitem(last=False)  # its file stays: it can come back
                entry = (session, now)
            elif self.journal is not None:
                self.journal.touch(session_id)
            self._sessions[session_id] = (entry[0], now)
            self._sessions.move_to_end(session_id)
            return entry[0]

    def drop(self, session_id: str) -> bool:
        with self._lock:
            had = self._sessions.pop(session_id, None) is not None
            if self.journal is not None:
                self.journal.delete(session_id)  # also after a restart, when not loaded
            return had

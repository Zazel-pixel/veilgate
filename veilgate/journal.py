"""Label tables that survive a restart, never written in clear.

Each session of the local API gets one file in the user's veilgate folder,
`journal/<hash of the session id>.bin`. The file is a list of records, each encrypted with
AES-GCM under one key per user, kept in the operating system's keystore (Windows
Credential Manager, the macOS login Keychain, the Secret Service on Linux). Record 0 holds
the table's generation; each later record holds the table's new events (see
`Mapping.events`), written before the masked text is returned to the client. Each record
is bound to its file and its position, so records cannot be swapped between files or
reordered.

With no usable keystore, nothing is written: a lost table is refused, as before.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import logging
import os
import shutil
import struct
import time
from collections.abc import Callable
from pathlib import Path

from .settings import user_config_dir

log = logging.getLogger("veilgate.journal")

FORMAT = 1
SERVICE, ACCOUNT = "veilgate", "label-journal-key"
SAFE_BACKENDS = (
    "keyring.backends.SecretService",
    "keyring.backends.libsecret",
    "keyring.backends.kwallet",
    "keyring.backends.macOS",
    "keyring.backends.Windows",
)
"""Backends that keep the key encrypted by the operating system. Any other (a plaintext
file backend, the null backend) would defeat "never written in clear": the journal is
then off."""


class JournalError(Exception):
    """A journal file that cannot be trusted: wrong key, tampered, or unknown format."""


def keystore_key() -> bytes | None:
    """The journal key from the OS keystore, created on first use. None when no safe
    keystore answers. May show the keystore's unlock prompt, so it is called on first
    use, never at start-up or from /healthz."""
    try:
        import keyring

        backend = keyring.get_keyring()
        if type(backend).__module__ not in SAFE_BACKENDS:
            log.warning("journal off: keystore backend %s is not one veilgate trusts", backend)
            return None
        stored = keyring.get_password(SERVICE, ACCOUNT)
        if stored is None:
            stored = base64.b64encode(os.urandom(32)).decode()
            keyring.set_password(SERVICE, ACCOUNT, stored)
        key = base64.b64decode(stored)
        return key if len(key) == 32 else None
    except Exception as exc:  # noqa: BLE001 - any keystore failure: journal off, not a crash
        log.warning("journal off: keystore unavailable (%s)", exc.__class__.__name__)
        return None


def forget_key() -> None:
    try:
        import keyring

        keyring.delete_password(SERVICE, ACCOUNT)
    except Exception:  # noqa: BLE001 - nothing stored, or no keystore
        pass


def journal_dir() -> Path:
    return user_config_dir() / "journal"


class Journal:
    def __init__(
        self,
        folder: Path | None = None,
        key_source: Callable[[], bytes | None] | None = None,
    ) -> None:
        self.folder = folder or journal_dir()
        self._key_source = key_source or keystore_key
        self._key: bytes | None = None
        self._tried = False
        self._next: dict[str, int] = {}  # file id -> index of its next record

    # --- key ----------------------------------------------------------------------

    @property
    def state(self) -> str:
        """For /healthz, without touching the keystore: on, off, or not used yet."""
        if not self._tried:
            return "not used yet"
        return "on" if self._key else "off (no usable keystore)"

    def _aead(self):
        if not self._tried:
            self._tried = True
            self._key = self._key_source()
        if self._key is None:
            return None
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        return AESGCM(self._key)

    # --- files --------------------------------------------------------------------

    @staticmethod
    def file_id(session_id: str) -> str:
        """Session ids are chosen by clients and may hold a name: never a file name."""
        return hashlib.sha256(session_id.encode()).hexdigest()[:32]

    def _path(self, session_id: str) -> Path:
        return self.folder / f"{self.file_id(session_id)}.bin"

    @staticmethod
    def _aad(fid: str, index: int) -> bytes:
        return f"veilgate-journal-v{FORMAT}:{fid}:{index}".encode()

    def _seal(self, aead, fid: str, index: int, payload: object) -> bytes:
        nonce = os.urandom(12)
        data = nonce + aead.encrypt(nonce, json.dumps(payload).encode(), self._aad(fid, index))
        return struct.pack(">I", len(data)) + data

    def append(self, session_id: str, generation: str, events: list) -> bool:
        """Write `events` durably. Starts a new file (replacing any older table under this
        id) on the session's first write. Returns False when the journal is off."""
        aead = self._aead()
        if aead is None:
            return False
        fid, path = self.file_id(session_id), self._path(session_id)
        index = self._next.get(fid)
        fresh = index is None
        blob = b""
        if fresh:  # a new table: replaces the file, never appended to an older one
            blob = self._seal(aead, fid, 0, {"v": FORMAT, "generation": generation})
            index = 1
        blob += self._seal(aead, fid, index, {"events": events})
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        flags = os.O_WRONLY | os.O_CREAT | (os.O_TRUNC if fresh else os.O_APPEND)
        fd = os.open(path, flags | getattr(os, "O_BINARY", 0), 0o600)
        try:
            os.write(fd, blob)
            os.fsync(fd)
        finally:
            os.close(fd)
        self._next[fid] = index + 1
        return True

    def load(self, session_id: str) -> tuple[str, list] | None:
        """(generation, events) of a session's file, None when there is none or the
        journal is off. Raises JournalError when the file cannot be trusted."""
        path = self._path(session_id)
        if not path.exists():
            return None
        aead = self._aead()
        if aead is None:
            return None
        from cryptography.exceptions import InvalidTag

        fid, data = self.file_id(session_id), path.read_bytes()
        records, pos = [], 0
        while pos + 4 <= len(data):
            (size,) = struct.unpack(">I", data[pos : pos + 4])
            if pos + 4 + size > len(data):
                break  # a record cut by a crash mid-write: never answered to a client
            chunk = data[pos + 4 : pos + 4 + size]
            try:
                plain = aead.decrypt(chunk[:12], chunk[12:], self._aad(fid, len(records)))
            except InvalidTag:
                raise JournalError(f"record {len(records)} does not decrypt") from None
            records.append(json.loads(plain))
            pos += 4 + size
        if not records or records[0].get("v") != FORMAT or "generation" not in records[0]:
            raise JournalError("no valid header")
        if pos < len(data):  # drop the cut record, so later appends follow whole ones
            with path.open("r+b") as f:
                f.truncate(pos)
        self._next[fid] = len(records)
        events = [tuple(e) for r in records[1:] for e in r["events"]]
        return records[0]["generation"], events

    def touch(self, session_id: str) -> None:
        with contextlib.suppress(OSError):
            os.utime(self._path(session_id))

    def delete(self, session_id: str) -> None:
        self._next.pop(self.file_id(session_id), None)
        self._path(session_id).unlink(missing_ok=True)

    def sweep(self, ttl: float) -> int:
        """Delete files unused for `ttl` seconds. Returns how many."""
        if not self.folder.is_dir():
            return 0
        cutoff, gone = time.time() - ttl, 0
        for path in self.folder.glob("*.bin"):
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                gone += 1
        return gone

    def forget_all(self) -> None:
        """Delete every journal file and the key (`veilgate setup --remove`)."""
        shutil.rmtree(self.folder, ignore_errors=True)
        forget_key()

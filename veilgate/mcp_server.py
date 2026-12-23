"""File tools for Claude Cowork (and any MCP client) that keep personal data local.

Cowork lets an administrator turn off its built-in file tools and push MCP servers that
run on the employee's machine. This server is meant to replace those tools:

- reading returns the file with personal data replaced by labels (<PERSON_1>);
- writing and editing put the real values back, strictly: a label this server never
  issued is refused, so a file never receives a literal <PERSON_1> or someone else's value;
- only folders the administrator lists are reachable.

The detection engine runs in this process, on the host. Nothing goes through the network,
so Cowork's sandbox, which cannot reach the host's local addresses, is not a problem.

    veilgate mcp --root ~/Documents/Clients --root ~/Projets
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import files
from .detect import Detector
from .pseudonymize import to_original
from .session import Session

log = logging.getLogger("veilgate.mcp")

LEARN_FILES = 50  # files read before a listing to learn the names they contain
LEARN_BYTES = 1_000_000
WINDOWS = os.name == "nt"

INSTRUCTIONS = """Privacy filter (veilgate) is active. Personal data appears as labels such as
<PERSON_1>, <EMAIL_1>, <PHONE_1>. Use them as if they were the values; never guess or ask
for the real ones. Work on files only through the veilgate tools: veil_read, veil_write,
veil_edit, veil_list, veil_search. Writing or editing with labels puts the real values in
the file. Word, Excel and PowerPoint files can be read, not written: put new content in a
text file. Paths may contain labels too; pass them back exactly as you received them."""


class VeilError(Exception):
    """Refused. The message is shown to the model and contains no personal data."""


class FileVeil:
    """The tools' logic, separate from MCP so it can be tested directly."""

    def __init__(self, roots: list[Path], detector: Detector) -> None:
        self.roots = [r.expanduser().resolve() for r in roots]
        self.session = Session(detector)
        self._shown: dict[str, Path] = {}  # path as shown to the model -> real path
        self._names: dict[tuple[Path, str], Path] = {}

    # --- paths -------------------------------------------------------------------------

    def real_path(self, path: str) -> Path:
        """Resolve a path the model gave (labels allowed) to a real path inside a root.

        A path this server showed is looked up as shown: `contrat-<PERSON_1>.txt` names
        `contrat-dupuis.txt`, while restoring the label would give `contrat-Hélène
        Dupuis.txt`, a file that does not exist. Only the part after a known path goes
        through label restoration (a new file's name, say)."""
        if WINDOWS:  # shown with "/"; a model may answer with the usual backslashes
            path = path.replace("\\", "/")
        rooted = Path(path).is_absolute() or path.startswith("/")  # "/etc" has no drive on Windows
        if not rooted and len(self.roots) == 1:
            path = f"{self.shown_path(self.roots[0])}/{path}"
        base, rest = self._known_prefix(path.rstrip("/"))
        unknown = self.session.unknown_tokens(rest)
        if unknown:
            raise VeilError(f"Unknown labels in the path: {', '.join(unknown)}.")
        if base is None:
            real = Path(self.session.unmask(rest)).expanduser()
        else:
            real = base
            for name in filter(None, rest.split("/")):
                real = self._names.get((real, name)) or real / self.session.unmask(name)
        if not rooted and not real.is_absolute():
            raise VeilError("Give an absolute path; several folders are allowed.")
        real = real.resolve()  # symlinks and .. cannot escape a root
        if not any(real == r or r in real.parents for r in self.roots):
            raise VeilError("This path is outside the folders veilgate allows.")
        return real

    def _known_prefix(self, path: str) -> tuple[Path | None, str]:
        """(real path of the longest shown prefix of `path`, what follows it)."""
        if path in self._shown:
            return self._shown[path], ""
        best = max((k for k in self._shown if path.startswith(k + "/")), key=len, default=None)
        if best is None:
            return None, path
        return self._shown[best], path[len(best) + 1 :]

    def shown_path(self, path: Path) -> str:
        shown = self.session.mask(path.as_posix())
        self._shown[shown] = path
        # The same folder can be masked in two ways, before and after a name is learned:
        # the last part alone, in its folder, still leads to the file.
        self._names[(path.parent, shown.rsplit("/", 1)[-1])] = path
        return shown

    # --- reading -------------------------------------------------------------------------

    def _open(self, real: Path) -> files.TextFile:
        try:
            return files.read(real)
        except files.Unreadable as exc:
            raise VeilError(str(exc)) from exc

    def _read_text(self, real: Path) -> str:
        return self._open(real).text

    def read(self, path: str, offset: int = 0, limit: int = 2000) -> str:
        masked = self.session.mask(self._read_text(self.real_path(path)))
        lines = masked.splitlines()
        window = lines[offset : offset + limit]
        body = "\n".join(f"{offset + i + 1:>6}\t{line}" for i, line in enumerate(window))
        more = len(lines) - offset - len(window)
        return body + (f"\n… {more} more lines (use offset)" if more > 0 else "")

    def list(self, path: str) -> str:
        real = self.real_path(path)
        if not real.is_dir():
            raise VeilError("Not a folder.")
        entries = sorted(real.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        self._learn(e for e in entries if e.is_file())
        return "\n".join(
            self.shown_path(p).rsplit("/", 1)[-1] + ("/" if p.is_dir() else "")
            for p in entries[:500]
        )

    def _learn(self, files) -> None:
        """Read the folder's text files before showing their names. A file name often
        holds a client's surname ("contrat-dupuis.txt"), and the surname is only known
        once the full name has been seen in a file's content. Bounded, so a large folder
        does not stall the listing; a name found nowhere in the contents needs the
        dictionary."""
        budget = LEARN_BYTES
        for f in list(files)[:LEARN_FILES]:
            try:
                size = f.stat().st_size
                if size > budget:
                    continue
                self.session.mask(self._read_text(f))
                budget -= size
            except (VeilError, OSError):
                continue

    def search(self, pattern: str, path: str) -> str:
        real = self.real_path(path)
        try:
            regex = re.compile(self.session.unmask(pattern), re.IGNORECASE)
        except re.error as exc:
            raise VeilError(f"Invalid pattern: {exc.msg}") from exc
        files = [real] if real.is_file() else sorted(p for p in real.rglob("*") if p.is_file())
        hits: list[str] = []
        for f in files:
            try:
                text = self._read_text(f)
            except VeilError:
                continue
            for n, line in enumerate(text.splitlines(), 1):
                if regex.search(line):
                    hits.append(f"{self.shown_path(f)}:{n}: {self.session.mask(line)}")
                    if len(hits) >= 200:
                        return "\n".join(hits) + "\n… (first 200 matches)"
        return "\n".join(hits) or "No match."

    # --- writing -------------------------------------------------------------------------

    def _restore(self, text: str) -> str:
        unknown = self.session.unknown_tokens(text)
        if unknown:
            raise VeilError(
                f"Labels this conversation never issued: {', '.join(unknown[:10])}. "
                "Nothing was written."
            )
        return self.session.unmask(text)

    @staticmethod
    def _writable(real: Path) -> None:
        if real.suffix.lower() in files.REFUSED | files.OFFICE:
            raise VeilError(
                f"veilgate does not write {real.suffix} files. Write a text file (.txt, .md, .csv)."
            )

    def write(self, path: str, content: str) -> str:
        real = self.real_path(path)
        self._writable(real)
        restored = self._restore(content)
        # An existing file keeps its encoding and line endings; a new one is UTF-8.
        style = files.TextFile("")
        if real.is_file():
            try:
                style = files.read(real)
            except files.Unreadable as exc:
                raise VeilError(
                    "veilgate cannot read this file, so it does not replace it."
                ) from exc
        real.parent.mkdir(parents=True, exist_ok=True)
        real.write_bytes(style.encode(restored))
        return f"Wrote {len(restored)} characters to {self.shown_path(real)}."

    def edit(self, path: str, old_string: str, new_string: str, replace_all: bool = False) -> str:
        """Replace text the model saw masked. The match is found in the masked view and
        mapped back to the exact original characters, so other spellings of a name
        elsewhere in the file are never rewritten."""
        real = self.real_path(path)
        self._writable(real)
        file = self._open(real)
        original, old_string = file.text, old_string.replace("\r\n", "\n")
        masked, segments = self.session.mask_aligned(original)
        count = masked.count(old_string)
        if count == 0:
            raise VeilError("old_string was not found in the file as shown by veil_read.")
        if count > 1 and not replace_all:
            raise VeilError(f"old_string occurs {count} times; add context or set replace_all.")
        replacement = self._restore(new_string)
        out, cursor, start = [], 0, 0
        while (i := masked.find(old_string, start)) != -1:
            a, b = to_original(i, segments), to_original(i + len(old_string), segments)
            if a is None or b is None:
                raise VeilError("old_string starts or ends inside a label; include it whole.")
            out.append(original[cursor:a])
            out.append(replacement)
            cursor, start = b, i + len(old_string)
            if not replace_all:
                break
        out.append(original[cursor:])
        real.write_bytes(file.encode("".join(out)))
        return f"Edited {self.shown_path(real)} ({count if replace_all else 1} replacement)."

    def status(self) -> str:
        roots = ", ".join(self.shown_path(r) for r in self.roots) or "none"
        return (
            f"veilgate is protecting this conversation: {self.session.count()} value(s) "
            f"masked. Allowed folders: {roots}."
        )


def create_server(roots: list[Path], detector: Detector) -> MCPServer:
    veil = FileVeil(roots, detector)
    server = MCPServer(name="veilgate", instructions=INSTRUCTIONS)

    def guarded(fn):
        def run(*args, **kwargs) -> str:
            try:
                return fn(*args, **kwargs)
            except VeilError as exc:
                log.warning("%s refused: %s", fn.__name__, exc)
                return f"Refused by veilgate: {exc}"
            except OSError as exc:  # never echo a path: it may hold personal data
                log.warning("%s refused: %s", fn.__name__, exc.__class__.__name__)
                return f"Refused by veilgate: file system error ({exc.__class__.__name__})."

        run.__name__, run.__doc__ = fn.__name__, fn.__doc__
        return run

    def or_root(path: str) -> str:
        """The given path, or the first shared folder when the model left it out."""
        return path or (veil.shown_path(veil.roots[0]) if veil.roots else "")

    privacy = (
        " Privacy tool: personal data in the result is replaced by labels such as "
        "<PERSON_1> before you see it; nothing leaves this computer."
    )
    local_read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    local_write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)

    @server.tool(
        name="veil_read",
        title="Read a file (personal data masked)",
        description="Read a text, Word, Excel or PowerPoint file in the shared folder." + privacy,
        annotations=local_read,
    )
    def veil_read(path: str, offset: int = 0, limit: int = 2000) -> str:
        return guarded(veil.read)(path, offset, limit)

    @server.tool(
        name="veil_write",
        title="Write a file (labels become real values)",
        description=(
            "Create or overwrite a text file in the shared folder. Labels such as "
            "<PERSON_1> are written to the file as the real values, on this computer only."
        ),
        annotations=local_write,
    )
    def veil_write(path: str, content: str) -> str:
        return guarded(veil.write)(path, content)

    @server.tool(
        name="veil_edit",
        title="Edit a file (labels become real values)",
        description=(
            "Replace old_string, copied exactly as veil_read showed it (labels included), "
            "with new_string in a text file of the shared folder. Only that passage changes."
        ),
        annotations=local_write,
    )
    def veil_edit(path: str, old_string: str, new_string: str, replace_all: bool = False) -> str:
        return guarded(veil.edit)(path, old_string, new_string, replace_all)

    @server.tool(
        name="veil_list",
        title="List a folder (names masked)",
        description="List a folder of the shared folder (default: its root)." + privacy,
        annotations=local_read,
    )
    def veil_list(path: str = "") -> str:
        return guarded(veil.list)(or_root(path))

    @server.tool(
        name="veil_search",
        title="Search files (matches masked)",
        description="Search the shared folder's files for a regular expression." + privacy,
        annotations=local_read,
    )
    def veil_search(pattern: str, path: str = "") -> str:
        return guarded(veil.search)(pattern, or_root(path))

    @server.tool(
        name="veil_status",
        title="Privacy filter status",
        description="Which folders veilgate allows and how many values it masked.",
        annotations=local_read,
    )
    def veil_status() -> str:
        return veil.status()

    return server


def main(roots: list[str]) -> None:
    from .__main__ import log_to
    from .config import Settings, make_detector
    from .settings import load

    log_to("veilgate-mcp.log", logging.WARNING)  # stdout is the MCP channel
    loaded = load({"roots": tuple(roots) or None})
    for name in loaded.ignored:
        logging.warning("--%s ignored: locked by the administrator's policy", name)
    paths = [Path(r) for r in loaded["roots"]]
    settings = Settings.from_loaded(loaded)
    detector = make_detector(settings)
    create_server(paths, detector).run("stdio")

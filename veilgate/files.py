"""Text out of the files an office computer holds, for masking.

Text files are read in the encoding they were saved in (UTF-8, UTF-16, or the Windows
Western code page of older programs and of Excel's CSV export) and written back the same
way, line endings included. Word, Excel and PowerPoint files are read only: their text is
extracted with the standard library, and what cannot be read as text (pictures, embedded
objects) is counted, never described. PDF and pictures stay refused.
"""

from __future__ import annotations

import contextlib
import re
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree

MAX_BYTES = 2_000_000
MAX_OFFICE_BYTES = 20_000_000
MAX_UNPACKED = 100_000_000
"""An Office file is a zip: a small one can unpack to gigabytes."""
OFFICE = {".docx", ".xlsx", ".xlsm", ".pptx"}
REFUSED = {
    ".pdf", ".doc", ".xls", ".ppt", ".odt", ".ods", ".odp", ".rtf", ".png", ".jpg", ".jpeg",
    ".gif", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".zip", ".7z", ".rar", ".msg",
}  # fmt: skip


class Unreadable(Exception):
    """The file is not shown. The message holds no personal data and no path."""


@dataclass(frozen=True)
class TextFile:
    text: str
    """With `\\n` line endings, whatever the file has."""
    encoding: str = "utf-8"
    newline: str = "\n"
    editable: bool = True

    def encode(self, text: str) -> bytes:
        """`text` as bytes in this file's encoding and line endings. A character the old
        code page lacks moves the file to UTF-8 rather than losing it."""
        body = text.replace("\r\n", "\n").replace("\n", self.newline)
        try:
            return body.encode(self.encoding)
        except UnicodeEncodeError:
            return body.encode("utf-8-sig")


def read(path: Path) -> TextFile:
    suffix = path.suffix.lower()
    if suffix in REFUSED:
        raise Unreadable(
            f"veilgate cannot inspect {suffix} files, so it does not show them. "
            "Ask the user for a text, Word or Excel version."
        )
    if not path.is_file():
        raise Unreadable("No such file.")
    limit = MAX_OFFICE_BYTES if suffix in OFFICE else MAX_BYTES
    if path.stat().st_size > limit:
        raise Unreadable(f"File too large for veilgate ({limit // 1_000_000} MB).")
    data = path.read_bytes()
    return _office(data, suffix) if suffix in OFFICE else decode(data)


# --- text -----------------------------------------------------------------------------

_MISREAD = re.compile(r"[^\W\d_][‚ƒ„…†‡ˆ‰‹•˜™›¢£¤¥¦§¨©«¬®¯°±´¶·¸»¿×÷][^\W\d_]")
"""A symbol inside a word: text of another code page read as Windows-1252. Its names would
be garbled, and a garbled name is not recognized, so the file is refused."""


def decode(data: bytes) -> TextFile:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif data.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8-sig"
    else:
        encoding = "utf-8"
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        text = None
        if encoding == "utf-8":
            encoding = "cp1252"
            with contextlib.suppress(UnicodeDecodeError):
                text = data.decode(encoding)
            if text is not None and _MISREAD.search(text):
                text = None
    if text is None or re.search(r"[\x00-\x08\x0e-\x1a\x1c-\x1f]", text):
        raise Unreadable("Not a text file veilgate can read; it does not show it.")
    newline = "\r\n" if "\r\n" in text else "\n"
    return TextFile(text.replace("\r\n", "\n"), encoding, newline)


# --- Office ---------------------------------------------------------------------------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _office(data: bytes, suffix: str) -> TextFile:
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                raise Unreadable("File too large for veilgate once unpacked.")
            extract = {".docx": _docx, ".pptx": _pptx}.get(suffix)
            text = extract(z) if extract else _xlsx(data)
            media = sum("/media/" in n or "/embeddings/" in n for n in z.namelist())
    except Unreadable:
        raise
    except Exception as exc:  # noqa: BLE001 - damaged, or protected by a password
        raise Unreadable(
            "This Office file cannot be read (damaged, or protected by a password)."
        ) from exc
    if media:
        text += f"\n\n[veilgate: {media} picture(s) or embedded object(s) not shown]"
    return TextFile(text, editable=False)


def _xml(z: zipfile.ZipFile, name: str) -> ElementTree.Element:
    raw = z.read(name)
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:  # never in a real Office file
        raise Unreadable("This Office file holds declarations veilgate refuses.")
    return ElementTree.fromstring(raw)


def _numbered(z: zipfile.ZipFile, pattern: str) -> list[str]:
    found = [(int(m[1] or 0), n) for n in z.namelist() if (m := re.fullmatch(pattern, n))]
    return [n for _, n in sorted(found)]


def _word_paragraph(p: ElementTree.Element) -> str:
    out = []
    for node in p.iter():
        if node.tag in (_W + "t", _W + "delText"):
            out.append(node.text or "")
        elif node.tag == _W + "tab":
            out.append("\t")
        elif node.tag in (_W + "br", _W + "cr"):
            out.append("\n")
        elif node.tag == _W + "noBreakHyphen":
            out.append("-")
    return "".join(out)


def _word_blocks(root: ElementTree.Element) -> list[str]:
    """Paragraphs, and tables with one line per row, in reading order."""
    out: list[str] = []
    for node in root:
        if node.tag == _W + "p":
            out.append(_word_paragraph(node))
        elif node.tag == _W + "tbl":
            for row in node.iter(_W + "tr"):
                cells = [
                    " ".join(_word_paragraph(p) for p in cell.iter(_W + "p"))
                    for cell in row.findall(_W + "tc")
                ]
                out.append("| " + " | ".join(cells) + " |")
        else:
            out.extend(_word_blocks(node))
    return out


def _docx(z: zipfile.ZipFile) -> str:
    parts = _numbered(z, r"word/header(\d*)\.xml") + ["word/document.xml"]
    for name in ("footnotes", "endnotes", "comments"):
        if f"word/{name}.xml" in z.namelist():
            parts.append(f"word/{name}.xml")
    parts += _numbered(z, r"word/footer(\d*)\.xml")
    blocks = ["\n".join(_word_blocks(_xml(z, name))).strip() for name in parts]
    return "\n\n".join(b for b in blocks if b)


def _pptx(z: zipfile.ZipFile) -> str:
    out = []
    notes = {n: None for n in _numbered(z, r"ppt/notesSlides/notesSlide(\d+)\.xml")}
    for label, names in (
        ("Slide", _numbered(z, r"ppt/slides/slide(\d+)\.xml")),
        ("Notes", list(notes)),
    ):
        for i, name in enumerate(names, 1):
            lines = [
                "".join(
                    "\n" if n.tag == _A + "br" else (n.text or "")
                    for n in p.iter()
                    if n.tag in (_A + "t", _A + "br")
                )
                for p in _xml(z, name).iter(_A + "p")
            ]
            out.append(f"## {label} {i}\n" + "\n".join(line for line in lines if line.strip()))
    return "\n\n".join(out)


def _xlsx(data: bytes) -> str:
    from openpyxl import load_workbook

    book = load_workbook(BytesIO(data), read_only=True, data_only=True)
    out, size = [], 0
    try:
        for sheet in book.worksheets:
            rows = []
            for row in sheet.iter_rows(values_only=True):
                cells = ["" if c is None else " ".join(str(c).split()) for c in row]
                while cells and not cells[-1]:
                    cells.pop()
                if not cells:
                    continue
                line = "| " + " | ".join(cells) + " |"
                size += len(line)
                if size > MAX_BYTES:
                    raise Unreadable("This workbook holds too much text for veilgate (2 MB).")
                rows.append(line)
            out.append(f"## {sheet.title}\n" + "\n".join(rows))
    finally:
        book.close()
    return "\n\n".join(out)

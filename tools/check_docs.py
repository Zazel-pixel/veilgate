"""Check that the documents agree with the code.

- every setting of veilgate/settings.py has a row in docs/CONFIGURATION.md, with the
  default the loader gives it;
- every other VEILGATE_* name the code mentions is documented there too;
- every relative link in the Markdown files points to a file that exists, and every
  #anchor to a heading in that file.

Run: uv run python tools/check_docs.py  (exit 1 on any problem)
"""

from __future__ import annotations

import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE_DIRS = ("veilgate", "integrations", "packaging")
CONFIG_DOC = ROOT / "docs" / "CONFIGURATION.md"
CODE_SUFFIXES = {".py", ".ts", ".json", ".iss", ".sh", ".command"}
# Not user settings: the build's version, and the text handed to a notification helper.
UNDOCUMENTED_OK = {"VEILGATE_VERSION", "VEILGATE_MESSAGE"}

VAR_RE = re.compile(r"VEILGATE_[A-Z_]+")
ROW_RE = re.compile(r"^\|\s*(`VEILGATE_[^|]+)\|\s*([^|]*)\|", re.M)
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*$", re.M)


def code_files() -> list[Path]:
    files = []
    for d in CODE_DIRS:
        for p in (ROOT / d).rglob("*"):
            if p.suffix in CODE_SUFFIXES and "test" not in p.name:
                files.append(p)
    return files


def documented_defaults() -> dict[str, list[str]]:
    """Variable -> the default cell's backticked values, from every table row naming it."""
    table: dict[str, list[str]] = {}
    for names, default in ROW_RE.findall(CONFIG_DOC.read_text(encoding="utf-8")):
        found, values = VAR_RE.findall(names), re.findall(r"`([^`]*)`", default)
        if len(found) > 1 and len(found) == len(values):
            # "`A` / `B` | `x` / `y`" rows pair names and defaults in order.
            table.update((name, [value]) for name, value in zip(found, values, strict=True))
        else:
            table.update((name, values) for name in found)
    return table


def default_text(value: object) -> str | None:
    """A default as CONFIGURATION.md writes it; None when it is empty (documented "unset")."""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, tuple):
        return ",".join(value) or None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value) if value != "" else None


def check_settings() -> list[str]:
    sys.path.insert(0, str(ROOT))
    from veilgate.settings import KEYS

    problems = []
    table = documented_defaults()
    doc_text = CONFIG_DOC.read_text(encoding="utf-8")
    known = {k.env for k in KEYS.values()}
    for key in KEYS.values():
        if key.env not in table:
            problems.append(f"{key.env} has no row in docs/CONFIGURATION.md")
            continue
        expected = default_text(key.default)
        documented = table[key.env]
        if expected is not None and documented and expected not in documented:
            problems.append(
                f"{key.env} defaults to {expected!r} in veilgate/settings.py, "
                f"docs/CONFIGURATION.md says {documented}"
            )
    for path in code_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel = path.relative_to(ROOT)
        for name in sorted(set(VAR_RE.findall(text)) - UNDOCUMENTED_OK - known):
            if not re.search(rf"`{name}(?![A-Z_])", doc_text):
                problems.append(f"{rel}: {name} is not documented in docs/CONFIGURATION.md")
    return problems


def slug(heading: str) -> str:
    """GitHub's anchor for a heading."""
    text = re.sub(r"[`*_]|\[([^\]]*)\]\([^)]*\)", r"\1", heading).strip().lower()
    text = "".join(c for c in text if c in " -" or unicodedata.category(c)[0] in "LN")
    return text.replace(" ", "-")


def tracked_files() -> set[Path] | None:
    """Files git tracks: a link to an ignored file works here and breaks on GitHub."""
    import subprocess

    try:
        out = subprocess.run(
            ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return {(ROOT / line).resolve() for line in out.splitlines()}


def check_links() -> list[str]:
    problems = []
    tracked = tracked_files()
    for md in ROOT.rglob("*.md"):
        if any(part in {".venv", "node_modules", "dist", "build", ".git"} for part in md.parts):
            continue
        text = re.sub(r"```.*?```", "", md.read_text(encoding="utf-8"), flags=re.S)
        for target in LINK_RE.findall(text):
            if re.match(r"[a-z]+:", target):
                continue
            file_part, _, anchor = target.partition("#")
            dest = (md.parent / file_part).resolve() if file_part else md
            rel = md.relative_to(ROOT)
            if not dest.exists() or (
                tracked is not None and dest.is_file() and dest not in tracked
            ):
                problems.append(f"{rel}: link to missing {target}")
                continue
            if anchor and dest.suffix == ".md":
                anchors = {slug(h) for h in HEADING_RE.findall(dest.read_text(encoding="utf-8"))}
                if anchor not in anchors:
                    problems.append(f"{rel}: link to missing anchor {target}")
    return problems


def main() -> int:
    problems = check_settings() + check_links()
    for p in problems:
        print(p)
    print(f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

"""Turn a sealed test set into the evaluation format, after checking it is the file whose
hash was committed before the code freeze.

    uv run python eval/import_blind.py /path/outside/git/set-1.jsonl --hash eval/sealed/set-1.sha256

Writes eval/sealed/set-1.jsonl (spans instead of `[[TYPE:value]]` markup) and records the
first run in eval/sealed/set-1.first-look, so that a second "first look" is refused.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import date
from pathlib import Path

MARK = re.compile(r"\[\[(PERSON|EMAIL|PHONE|IBAN|NIR|SIRET|ADDRESS):(.+?)\]\]")


def convert(text: str) -> tuple[str, list[dict]]:
    """Plain text and its gold spans."""
    out, spans, pos = [], [], 0
    for m in MARK.finditer(text):
        out.append(text[pos : m.start()])
        start = sum(map(len, out))
        out.append(m[2])
        spans.append({"start": start, "end": start + len(m[2]), "label": m[1], "origin": "sealed"})
        pos = m.end()
    out.append(text[pos:])
    plain = "".join(out)
    if "[[" in plain:
        raise ValueError("unbalanced markup")
    return plain, spans


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path)
    parser.add_argument("--hash", type=Path, required=True, help="the committed .sha256 file")
    args = parser.parse_args()
    expected = args.hash.read_text().split()[0]
    actual = hashlib.sha256(args.source.read_bytes()).hexdigest()
    if actual != expected:
        sys.exit(f"refused: {args.source} is not the sealed file ({actual} != {expected})")
    marker = args.hash.with_suffix(".first-look")
    if marker.exists():
        sys.exit(f"refused: this set already had its first look ({marker.read_text().strip()})")
    rows = []
    for number, line in enumerate(args.source.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        doc = json.loads(line)
        text, spans = convert(doc["text"])
        kind = "clean" if doc["kind"] == "clean" else doc["kind"]
        if kind == "clean" and spans:
            sys.exit(f"line {number}: a clean document holds marked values")
        rows.append({"id": doc["id"], "kind": kind, "text": text, "spans": spans})
    target = args.hash.with_suffix(".jsonl")
    target.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    marker.write_text(f"imported {date.today().isoformat()}, sha256 {actual}\n")
    print(f"{len(rows)} documents, {sum(len(r['spans']) for r in rows)} values -> {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Build a French test set from a public corpus written by others.

    uv run python -I eval/import_public.py           # downloads the pinned file, then converts
    uv run python -I eval/import_public.py --source /path/to/test.jsonl

Corpus: ai4privacy "open-pii-masking-500k", validation split, CC BY 4.0
(https://huggingface.co/datasets/ai4privacy/open-pii-masking-500k-ai4privacy), revision
pinned below. Its texts are synthetic. Only French rows are kept, and a seeded sample of
SAMPLE of them is written to eval/public/fr.jsonl (ignored by git: the data is not
redistributed, only the figures measured on it).

Labels are mapped to veilgate's types. A given name followed by a surname becomes one
PERSON value; a building number next to a street becomes one ADDRESS. Types veilgate does
not claim to detect (identity card, passport, tax, driving licence and social numbers in
foreign formats, dates, ages, cities alone) are left out of the set and counted in
eval/public/fr.stats.json, so the gap is stated rather than hidden.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
import urllib.request
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
REPO = "ai4privacy/open-pii-masking-500k-ai4privacy"
REVISION = "506996d625ed970a0063432daf6007cf4a3a48e3"
FILE = "data/validation/test.jsonl"
URL = f"https://huggingface.co/datasets/{REPO}/resolve/{REVISION}/{FILE}"
SAMPLE = 2000
COVERED = {
    "GIVENNAME": "PERSON",
    "SURNAME": "PERSON",
    "EMAIL": "EMAIL",
    "TELEPHONENUM": "PHONE",
    "STREET": "ADDRESS",
    "BUILDINGNUM": "ADDRESS",
    "CREDITCARDNUMBER": "CARD",
}
NOT_CLAIMED = {"IDCARDNUM", "PASSPORTNUM", "TAXNUM", "DRIVERLICENSENUM", "SOCIALNUM"}
JOIN = {"PERSON": re.compile(r"\s+"), "ADDRESS": re.compile(r"[\s,]*")}


def spans_of(text: str, mask: list[dict]) -> list[dict]:
    """Covered values as gold spans, adjacent parts of one name or address merged."""
    parts = sorted(
        (m["start"], m["end"], COVERED[m["label"]]) for m in mask if m["label"] in COVERED
    )
    merged: list[list] = []
    for start, end, label in parts:
        if merged:
            prev = merged[-1]
            gap = text[prev[1] : start]
            if prev[2] == label and label in JOIN and JOIN[label].fullmatch(gap):
                prev[1] = end
                continue
        merged.append([start, end, label])
    return [{"start": s, "end": e, "label": lab} for s, e, lab in merged]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, help="an already downloaded copy of the file")
    args = parser.parse_args()
    out_dir = HERE / "public"
    out_dir.mkdir(exist_ok=True)
    source = args.source
    if source is None:
        source = out_dir / "raw-test.jsonl"
        if not source.exists():
            print(f"downloading {URL}")
            urllib.request.urlretrieve(URL, source)

    french = []
    with source.open(encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            if row.get("language") == "fr":
                french.append(row)
    random.Random(2026).shuffle(french)
    rows, uncovered, covered = [], Counter(), Counter()
    for row in french[:SAMPLE]:
        text = row["source_text"]
        spans = spans_of(text, row["privacy_mask"])
        for s in spans:
            s["origin"] = row.get("region") or "unknown"
            covered[s["label"]] += 1
        uncovered.update(m["label"] for m in row["privacy_mask"] if m["label"] in NOT_CLAIMED)
        rows.append({"id": str(row["uid"]), "kind": "public", "text": text, "spans": spans})
    target = out_dir / "fr.jsonl"
    target.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    stats = {
        "corpus": f"{REPO}@{REVISION}",
        "licence": "CC BY 4.0, ai4privacy",
        "french_rows": len(french),
        "sampled_rows": len(rows),
        "values_by_type": dict(covered),
        "left_out_not_claimed": dict(uncovered),
    }
    (out_dir / "fr.stats.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(json.dumps(stats, indent=2))
    print(f"-> {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

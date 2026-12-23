"""Build veilgate/data/fr_first_names.txt from the INSEE "Fichier des prénoms".

Source: INSEE, Fichier des prénoms, édition 2023 (data 1900-2022),
https://www.insee.fr/fr/statistiques/7633685 — Licence Ouverte / Open Licence 2.0 (Etalab).

Usage: python tools/build_first_names.py nat2022.csv [min_births]
"""

import csv
import sys
import unicodedata
from collections import Counter
from pathlib import Path


def main() -> None:
    src = Path(sys.argv[1])
    min_births = int(sys.argv[2]) if len(sys.argv) > 2 else 100
    totals: Counter[str] = Counter()
    with src.open(encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter=";"):
            name = row["preusuel"]
            if name.startswith("_") or len(name) < 2:
                continue
            totals[unicodedata.normalize("NFC", name).casefold()] += int(row["nombre"])
    names = sorted(n for n, c in totals.items() if c >= min_births)
    out = Path(__file__).resolve().parent.parent / "veilgate" / "data" / "fr_first_names.txt"
    header = (
        f"# French first names given at least {min_births} times in France, 1900-2022.\n"
        "# Source: INSEE, Fichier des prénoms (édition 2023), Licence Ouverte 2.0 (Etalab).\n"
    )
    out.write_text(header + "\n".join(names) + "\n", encoding="utf-8")
    print(f"{len(names)} names -> {out}")


if __name__ == "__main__":
    main()

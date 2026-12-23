"""Measure detection and leakage on the test sets, write eval/RESULTS.md and
eval/out/results.json.

    uv run python eval/run.py            # Presidio alone, standard, standard+list
    uv run python eval/run.py --llm      # also thorough (needs Ollama, slow)

Every row builds its detector the way the product does, through the settings loader, at
one detection level. A `presidio-alone` row shows what Presidio's own recognizers find
with the same French language model, as a baseline.

Two numbers matter most:
- leak rate: share of personal values still readable in what would be sent upstream,
  after the whole pipeline (detection + propagation of every detected value).
- false masks: clean instructions (no personal data) in which something got masked.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import platform
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path

from veilgate.config import Settings, make_detector
from veilgate.detect import Span
from veilgate.pseudonymize import pseudonymize_request
from veilgate.settings import __version__, load

HERE = Path(__file__).parent
GOLD_TO_ENTITY = {
    "PERSON": "PERSON",
    "EMAIL": "EMAIL_ADDRESS",
    "PHONE": "PHONE_NUMBER",
    "IBAN": "IBAN_CODE",
    "NIR": "FR_NIR",
    "SIRET": "FR_SIRET",
    "ADDRESS": "FR_ADDRESS",
    "CARD": "CREDIT_CARD",
}
TITLE_WORDS = frozenset(
    {"mme", "madame", "monsieur", "mlle", "mademoiselle", "dr", "docteur", "maître", "pr", "et"}
)
"""A title or "et" left visible ("Mme" of "Mme Delphine Gautier") does not make a name
partly visible."""
LISTED_SHARE = 0.5
"""standard+list loads this share of each set's names as the client list: a real list is
never complete."""
NOWHERE = Path("/nonexistent/veilgate")
"""Neither this machine's policy nor the developer's own settings change a measurement."""


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95 % Wilson score interval for k successes out of n."""
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


class PresidioAlone:
    """Presidio's stock recognizers, configured for French, with the same spaCy model:
    the baseline a team would get without veilgate's French rules."""

    ENTITIES = ("PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "IBAN_CODE", "CREDIT_CARD", "IP_ADDRESS")

    def __init__(self, model: str = "fr_core_news_md") -> None:
        from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
        from presidio_analyzer.nlp_engine import NlpEngineProvider
        from presidio_analyzer.predefined_recognizers import (
            CreditCardRecognizer,
            EmailRecognizer,
            IbanRecognizer,
            IpRecognizer,
            PhoneRecognizer,
            SpacyRecognizer,
        )

        nlp = NlpEngineProvider(
            nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": "fr", "model_name": model}],
            }
        ).create_engine()
        registry = RecognizerRegistry(supported_languages=["fr"])
        for rec in (
            SpacyRecognizer(supported_language="fr"),
            EmailRecognizer(supported_language="fr"),
            PhoneRecognizer(supported_language="fr", supported_regions=("FR",)),
            IbanRecognizer(supported_language="fr"),
            CreditCardRecognizer(supported_language="fr"),
            IpRecognizer(supported_language="fr"),
        ):
            registry.add_recognizer(rec)
        self.engine = AnalyzerEngine(nlp_engine=nlp, registry=registry, supported_languages=["fr"])

    def detect(self, text: str) -> list[Span]:
        found = self.engine.analyze(text=text, language="fr", entities=list(self.ENTITIES))
        return [Span(r.start, r.end, r.entity_type, r.score) for r in found if r.score >= 0.5]


def detector_for(row: str, rows: list[dict]):
    if row == "presidio-alone":
        return PresidioAlone()
    from veilgate.dictionary import Dictionary

    level = "standard" if row == "standard+list" else row
    settings = Settings.from_loaded(
        load(environ={"VEILGATE_LEVEL": level}, policy=NOWHERE, user=NOWHERE)
    )
    det = make_detector(settings)
    if row == "standard+list":
        det.dictionary = Dictionary(listed_names(rows, LISTED_SHARE))
    return det


def overlaps(a: dict, s) -> bool:
    return s.start < a["end"] and a["start"] < s.end


def listed_names(rows: list[dict], share: float) -> list:
    """The client list a company would load as a dictionary: a seeded share of the
    set's person names (a real list is never complete)."""
    import random

    from veilgate.dictionary import Entry

    people = sorted(
        {
            r["text"][g["start"] : g["end"]]
            for r in rows
            for g in r["spans"]
            if g["label"] == "PERSON"
        }
    )
    random.Random(7).shuffle(people)
    return [Entry(p, "PERSON", False) for p in people[: int(len(people) * share)]]


def evaluate(rows: list[dict], level_row: str) -> dict:
    det = detector_for(level_row, rows)
    det.detect("Échauffement du modèle.")
    tp, fn, fp = Counter(), Counter(), Counter()
    leaks, partial, totals = Counter(), Counter(), Counter()
    by_origin = defaultdict(lambda: [0, 0])  # origin -> [found, total]
    false_masks: Counter[str] = Counter()
    clean_hit = 0
    docs_with_leak = 0
    timings = []

    for row in rows:
        text = row["text"]
        t0 = time.perf_counter()
        spans = det.detect(text)
        body = {"messages": [{"role": "user", "content": text}]}
        pseudonymize_request(body, det)
        timings.append((time.perf_counter() - t0) * 1000)
        sent = body["messages"][0]["content"]

        if row["kind"] == "clean":
            if spans:
                clean_hit += 1
                for s in spans:
                    false_masks[f"{text[s.start : s.end]} ({s.entity})"] += 1
            continue

        leaked_here = False
        for g in row["spans"]:
            label, value = g["label"], text[g["start"] : g["end"]]
            entity = GOLD_TO_ENTITY[label]
            hit = any(overlaps(g, s) and s.entity == entity for s in spans)
            (tp if hit else fn)[label] += 1
            totals[label] += 1
            if value in sent:
                leaks[label] += 1
                leaked_here = True
            elif label == "PERSON" and any(
                len(p) >= 3 and p.casefold().rstrip(".") not in TITLE_WORDS and p in sent
                for p in value.replace("-", " ").split()
            ):
                partial[label] += 1
            if label == "PERSON":
                by_origin[g["origin"]][1] += 1
                by_origin[g["origin"]][0] += hit
        docs_with_leak += leaked_here
        for s in spans:
            if not any(
                overlaps(g, s) and GOLD_TO_ENTITY[g["label"]] == s.entity for g in row["spans"]
            ):
                fp[s.entity] += 1
                false_masks[f"{text[s.start : s.end]} ({s.entity})"] += 1

    labels = list(GOLD_TO_ENTITY)
    per_label = {}
    for label in labels:
        entity = GOLD_TO_ENTITY[label]
        p_den = tp[label] + fp[entity]
        per_label[label] = {
            "n": totals[label],
            "recall": tp[label] / totals[label] if totals[label] else None,
            "precision": tp[label] / p_den if p_den else None,
            "leak": leaks[label] / totals[label] if totals[label] else None,
            "partial_leak": partial[label] / totals[label] if totals[label] else None,
        }
    n_values = sum(totals.values())
    n_leaked, n_partial = sum(leaks.values()), sum(partial.values())
    pii_docs = sum(r["kind"] != "clean" for r in rows)
    return {
        "row": level_row,
        "per_label": per_label,
        "n_values": n_values,
        "leaked": n_leaked,
        "leak_rate": n_leaked / n_values,
        "leak_interval": wilson(n_leaked, n_values),
        "partial_leak_rate": n_partial / n_values,
        "exposed_rate": (n_leaked + n_partial) / n_values,
        "exposed_interval": wilson(n_leaked + n_partial, n_values),
        "docs": pii_docs,
        "docs_with_leak": docs_with_leak,
        "docs_with_leak_rate": docs_with_leak / pii_docs if pii_docs else None,
        "clean_docs": sum(r["kind"] == "clean" for r in rows),
        "clean_docs_with_mask": clean_hit,
        "false_masks": false_masks.most_common(15),
        "person_recall_by_origin": {
            o: {"recall": f / t, "n": t} for o, (f, t) in sorted(by_origin.items())
        },
        "ms_per_doc_median": statistics.median(timings),
        "ms_per_doc_p95": statistics.quantiles(timings, n=20)[18],
    }


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f} %"


SETS = [
    (
        "holdout-2",
        "holdout2.jsonl",
        "Fresh. Markdown and TSV tables, split form fields, JSON, chat logs, titles, "
        "lists, English and lowercase names. Committed before the round-2 code and "
        "measured once, but written by the author of those fixes. **Read these numbers "
        "first.**",
    ),
    (
        "holdout-1",
        "holdout.jsonl",
        "`SURNAME Firstname`, titles, CSV rows, signatures, lowercase names, English. "
        "Honest in round 1 (12.5 % leaked); its failures drove round 2, so it is now a "
        "development set.",
    ),
    ("dev", "dataset.jsonl", "Used while building the recognizers from the start."),
]
OPTIONAL_SETS = [
    (
        "public",
        "public/fr.jsonl",
        "Written by others: 2,000 French rows sampled from ai4privacy's open-pii-masking-500k "
        "(CC BY 4.0), short synthetic sentences from France, Switzerland and Canada. Not "
        "committed; rebuild with `eval/import_public.py`. Its identity, passport, tax and "
        "licence numbers are left out (see `eval/public/fr.stats.json`).",
    ),
    (
        "sealed-1",
        "sealed/set-1.jsonl",
        "Written by an agent that never saw the code, from `eval/sealed/BRIEF.md`; its hash "
        "was committed before it was measured. Not committed; see `eval/import_blind.py`.",
    ),
    (
        "sealed-2",
        "sealed/set-2.jsonl",
        "Same brief, a new agent, written after round 3 to measure it blind; hash committed "
        "before it was measured. Not committed.",
    ),
]


def interval(iv) -> str:
    return "" if not iv else f" ({100 * iv[0]:.1f}–{100 * iv[1]:.1f})"


def render(sets: dict[str, list[dict]], sizes: dict[str, int], run: dict) -> str:
    fresh, dev = SETS[0][0], "dev"
    out = [
        "# Evaluation results",
        "",
        "Generated by `eval/run.py`. Reproduce with `uv run python eval/generate.py && "
        "uv run python eval/run.py --llm`. Every value in every set is synthetic. "
        "How the sets were used over time: [HISTORY.md](HISTORY.md). The claims built on "
        "these figures, and who produced each piece of evidence: "
        "[docs/EVIDENCE.md](../docs/EVIDENCE.md).",
        "",
    ]
    for name, file, desc in SETS:
        out.append(f"- **{name}** ({sizes[name]} documents, `eval/{file}`): {desc}")
    out += [
        "",
        f"Run {run['date']}, veilgate {run['version']}, {run['machine']}.",
        "",
        "Rows: `presidio-alone` is Presidio's own recognizers configured for French with the "
        "same language model, as a baseline. The others are veilgate's detection levels, "
        f"built through the settings loader; `standard+list` loads {int(LISTED_SHARE * 100)} % "
        "of each set's names as the client list. **Leaked**: the value reached the model "
        "whole. **Exposed**: leaked, or a name only partly masked. Intervals are 95 % "
        "Wilson intervals.",
        "",
        "## Summary",
        "",
        "| set | row | values | leaked | exposed | documents with a leak "
        "| clean prompts with a false mask | median per document |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, _, _ in SETS:
        for r in sets[name]:
            out.append(
                f"| {name} | `{r['row']}` | {r['n_values']} | {pct(r['leak_rate'])}"
                f"{interval(r['leak_interval'])} | {pct(r['exposed_rate'])}"
                f"{interval(r['exposed_interval'])} | {r['docs_with_leak']} / {r['docs']} | "
                f"{r['clean_docs_with_mask']} / {r['clean_docs']} | "
                f"{r['ms_per_doc_median']:.0f} ms |"
            )

    def standard(name: str) -> dict:
        return next(r for r in sets[name] if r["row"] == "standard")

    f0, d0 = standard(fresh), standard(dev)
    out += [
        "",
        "## Per entity type (`standard`)",
        "",
        f"| type | recall {fresh} | leaked {fresh} | recall {dev} | leaked {dev} "
        f"| precision {dev} |",
        "|---|---|---|---|---|---|",
    ]
    for label in GOLD_TO_ENTITY:
        h, d = f0["per_label"][label], d0["per_label"][label]
        out.append(
            f"| {label} | {pct(h['recall'])} (n={h['n']}) | {pct(h['leak'])} | "
            f"{pct(d['recall'])} (n={d['n']}) | {pct(d['leak'])} | {pct(d['precision'])} |"
        )
    out += [
        "",
        "Recall counts a value as found when a span of the right type overlaps it. "
        "A value can be missed by detection and still not leak, because every detected "
        "value is masked everywhere it appears in the request.",
        "",
        "## Person names by origin (`standard`)",
        "",
        f"| origin | recall {fresh} | recall {dev} |",
        "|---|---|---|",
    ]
    origins = sorted(set(f0["person_recall_by_origin"]) | set(d0["person_recall_by_origin"]))
    for o in origins:
        cells = []
        for r in (f0, d0):
            m = r["person_recall_by_origin"].get(o)
            cells.append(f"{pct(m['recall'])} (n={m['n']})" if m else "n/a")
        out.append(f"| {o} | {cells[0]} | {cells[1]} |")
    for name, _, _ in SETS:
        r = standard(name)
        out += [
            "",
            f"## Most frequent false masks ({name}, `standard`)",
            "",
            "| masked text (type) | count |",
            "|---|---|",
        ]
        for text, n in r["false_masks"] or [("none", 0)]:
            cell = text.replace("|", r"\|").replace("\n", " ")
            out.append(f"| {cell} | {n} |")
    return "\n".join(out) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--quick", action="store_true", help="the standard level only")
    parser.add_argument(
        "--llm", action="store_true", help="also the thorough level (local model, slow)"
    )
    parser.add_argument(
        "--only", help="measure this set alone and merge it into the last full results"
    )
    parser.add_argument(
        "--rows", help="measure these rows alone (comma-separated) and merge them likewise"
    )
    parser.add_argument(
        "--max-leak", type=float, help="exit 1 if standard leaks more than this share in a set"
    )
    parser.add_argument(
        "--max-false-masks",
        type=float,
        help="exit 1 if more than this share of clean prompts get a mask (standard)",
    )
    args = parser.parse_args()
    if args.rows:
        rows = args.rows.split(",")
    elif args.quick:
        rows = ["standard"]
    else:
        rows = ["presidio-alone", "standard", "standard+list", *(["thorough"] if args.llm else [])]
    import subprocess

    def git(*cmd: str) -> str:
        done = subprocess.run(["git", *cmd], cwd=HERE.parent, capture_output=True, text=True)
        return done.stdout.strip()

    commit = git("rev-parse", "--short", "HEAD")
    if git("status", "--porcelain", "--", "veilgate"):
        commit += "+changes"  # the detection code differs from that commit
    run = {
        "commit": commit,
        "date": datetime.date.today().isoformat(),
        "version": __version__,
        "machine": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
        "rows": rows,
    }
    sets, sizes = {}, {}
    worst = 0.0
    clean_total = clean_masked = 0
    global SETS
    SETS = SETS + [entry for entry in OPTIONAL_SETS if (HERE / entry[1]).exists()]
    previous = HERE / "out" / "results.json"
    merge = args.only or args.rows
    if merge:
        if (args.only and args.only not in {n for n, _, _ in SETS}) or not previous.exists():
            raise SystemExit(f"--only needs a known set and an earlier full run ({previous})")
        sets.update(json.loads(previous.read_text())["sets"])
    for name, file, _ in SETS:
        data = [json.loads(line) for line in (HERE / file).open(encoding="utf-8")]
        sizes[name] = len(data)
        if args.only and name != args.only:
            continue
        kept = [r for r in sets.get(name, []) if r["row"] not in rows] if merge else []
        sets[name] = kept
        for row in rows:
            r = evaluate(data, row)
            if row == "standard":
                worst = max(worst, r["leak_rate"])
                clean_total += r["clean_docs"]
                clean_masked += r["clean_docs_with_mask"]
            print(
                f"{name:9} {row:15} leak={pct(r['leak_rate'])}{interval(r['leak_interval'])} "
                f"exposed={pct(r['exposed_rate'])} false_masks={r['clean_docs_with_mask']}"
            )
            sets[name].append(r)
    if args.max_leak is not None and worst > args.max_leak:
        print(f"FAIL: worst leak rate {pct(worst)} exceeds {pct(args.max_leak)}")
        raise SystemExit(1)
    false_share = clean_masked / clean_total if clean_total else 0.0
    print(f"false masks: {clean_masked}/{clean_total} clean prompts ({pct(false_share)})")
    if args.max_false_masks is not None and false_share > args.max_false_masks:
        print(f"FAIL: false-mask share {pct(false_share)} exceeds {pct(args.max_false_masks)}")
        raise SystemExit(1)
    if args.quick:
        return
    (HERE / "out").mkdir(exist_ok=True)
    (HERE / "out" / "results.json").write_text(
        json.dumps({"run": run, "sets": sets}, indent=2, ensure_ascii=False)
    )
    (HERE / "RESULTS.md").write_text(render(sets, sizes, run), encoding="utf-8")
    print("-> eval/RESULTS.md, eval/out/results.json")


if __name__ == "__main__":
    main()

"""The evidence tooling: sealed-set import, intervals, claims."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))
sys.path.insert(0, str(ROOT / "tools"))
import gen_evidence  # noqa: E402
import import_blind  # noqa: E402


def test_markup_becomes_spans():
    text, spans = import_blind.convert(
        "Écrire à [[PERSON:Hélène Dupuis]] ([[EMAIL:h@exemple.fr]])."
    )
    assert text == "Écrire à Hélène Dupuis (h@exemple.fr)."
    assert [text[s["start"] : s["end"]] for s in spans] == ["Hélène Dupuis", "h@exemple.fr"]


def test_sealed_set_must_match_its_hash_and_is_looked_at_once(tmp_path):
    source = tmp_path / "set.jsonl"
    source.write_text(
        json.dumps({"id": "1", "kind": "email", "text": "À [[PERSON:Paul Girard]]."}) + "\n"
    )
    sealed = tmp_path / "set-1.sha256"
    script = [
        sys.executable,
        str(ROOT / "eval" / "import_blind.py"),
        str(source),
        "--hash",
        str(sealed),
    ]
    sealed.write_text("0" * 64 + "\n")
    assert "refused" in subprocess.run(script, capture_output=True, text=True).stderr
    sealed.write_text(hashlib.sha256(source.read_bytes()).hexdigest() + "\n")
    assert subprocess.run(script, capture_output=True).returncode == 0
    assert json.loads(sealed.with_suffix(".jsonl").read_text())["spans"][0]["label"] == "PERSON"
    second = subprocess.run(script, capture_output=True, text=True)
    assert "already had its first look" in second.stderr


def test_wilson_interval():
    assert gen_evidence.wilson(11, 531) == [1.2, 3.7]
    assert gen_evidence.wilson(0, 504)[0] == 0.0


def test_claims_and_documents_agree():
    assert gen_evidence.check() == []


@pytest.mark.parametrize("claim", gen_evidence.claims(), ids=lambda c: c["id"])
def test_every_claim_says_who_and_how(claim):
    for field in ("sentence", "scope", "kind", "produced_by", "reproduce"):
        assert claim.get(field), field

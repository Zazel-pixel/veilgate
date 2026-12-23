"""Optional detector backed by a local language model (Ollama).

Rules and spaCy miss what has no regular shape: names typed in lowercase, names inside
English sentences, a name alone in a JSON string. A local model reads those the way a
person would. It runs on this machine, so no text leaves it.

The model is only asked for people and street addresses; emails, phones, IBANs and ID
numbers are better served by validated patterns. Its answer is never trusted as is: a
string is kept only if it occurs in the text, so an invented name cannot mask anything
and cannot leak anything either.
"""

from __future__ import annotations

import json
import logging
import re

import httpx
from presidio_analyzer import EntityRecognizer, RecognizerResult

log = logging.getLogger("veilgate.llm")

LANG = "fr"

PROMPT = """You find personal data in text for a privacy filter.

List, copied exactly as written in the text (same spelling, same case):
- "people": every name of a real person, full or partial, in any language and any case,
  including names inside code, JSON, tables or lists;
- "addresses": every street address (number and street).

Do not list companies, brands, products, cities or countries alone, job titles, or
ordinary words. If there is nothing, return empty lists.

Text:
<<<
{text}
>>>"""

SCHEMA = {
    "type": "object",
    "properties": {
        "people": {"type": "array", "items": {"type": "string"}},
        "addresses": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["people", "addresses"],
}


def parse_spec(spec: str, url: str | None = None) -> tuple[str, str]:
    """`ollama:qwen3:8b` -> (base url, model). The URL is the `llm_url` setting."""
    backend, _, model = spec.partition(":")
    if backend != "ollama" or not model:
        raise ValueError("VEILGATE_LLM must look like 'ollama:<model>', e.g. 'ollama:qwen3:8b'")
    return (url or "http://127.0.0.1:11434").rstrip("/"), model


def _plausible(value: str, kind: str) -> str | None:
    """Trim what the model returns to something shaped like a name or an address."""
    if len(value) < 3:
        return None
    if kind == "addresses":
        # A street address has a number; a city alone ("Lyon") is not one.
        return value if any(ch.isdigit() for ch in value) else None
    words = value.split()
    if len(words) > 4:
        # The model sometimes runs on past the name ("Inès Belkacem called about...").
        # Keep the leading capitalized words, or nothing.
        lead = []
        for w in words:
            if not w[:1].isupper():
                break
            lead.append(w)
        words = lead if 1 < len(lead) <= 4 else []
    if any(ch.isdigit() or ch in '@<>{}[]"=:' for ch in " ".join(words)):
        return None
    return " ".join(words) or None


class LlmUnavailable(RuntimeError):
    """The local model did not answer and the policy is to refuse rather than degrade."""


class LlmRecognizer(EntityRecognizer):
    MAX_CHARS = 12_000  # longer texts are read in windows

    def __init__(
        self, spec: str, timeout: float = 60.0, on_failure: str = "block", url: str | None = None
    ) -> None:
        super().__init__(
            supported_entities=["PERSON", "FR_ADDRESS"], supported_language=LANG, name="LLM"
        )
        self.base_url, self.model = parse_spec(spec, url)
        self.client = httpx.Client(base_url=self.base_url, timeout=timeout)
        self.failures = 0
        if on_failure not in ("block", "rules"):
            raise ValueError("on_failure must be 'block' or 'rules'")
        self.on_failure = on_failure

    def load(self) -> None:
        pass

    def reachable(self) -> bool:
        try:
            return self.client.get("/api/tags", timeout=3).is_success
        except httpx.HTTPError:
            return False

    def ask(self, text: str) -> dict[str, list[str]]:
        resp = self.client.post(
            "/api/chat",
            json={
                "model": self.model,
                "messages": [{"role": "user", "content": PROMPT.format(text=text)}],
                "format": SCHEMA,
                "stream": False,
                "think": False,
                "options": {"temperature": 0},
            },
        )
        resp.raise_for_status()
        data = json.loads(resp.json()["message"]["content"])
        return {k: [v for v in data.get(k, []) if isinstance(v, str)] for k in SCHEMA["required"]}

    def analyze(self, text, entities, nlp_artifacts=None):
        out: list[RecognizerResult] = []
        for start in range(0, len(text), self.MAX_CHARS):
            window = text[start : start + self.MAX_CHARS]
            try:
                found = self.ask(window)
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                # Counted and logged, never the text. By default the request is refused:
                # silently falling back to the rules would lower protection unseen.
                self.failures += 1
                log.warning("local model unavailable (%s)", exc.__class__.__name__)
                if self.on_failure == "block":
                    raise LlmUnavailable(exc.__class__.__name__) from exc
                return out
            for kind, entity in (("people", "PERSON"), ("addresses", "FR_ADDRESS")):
                if entity not in entities:
                    continue
                for value in found[kind]:
                    value = _plausible(value.strip(), kind)
                    if not value:
                        continue
                    pattern = re.compile(rf"(?<!\w){re.escape(value)}(?!\w)", re.IGNORECASE)
                    for m in pattern.finditer(window):
                        out.append(
                            RecognizerResult(entity, start + m.start(), start + m.end(), 0.75)
                        )
        return out

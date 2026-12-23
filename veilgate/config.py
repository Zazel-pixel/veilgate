from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .settings import (  # noqa: F401 - re-exported for existing callers
    DEFAULT_ALLOW,
    DEFAULT_ENTITIES,
    DEFAULT_LLM,
    LEVELS,
    Loaded,
    load,
    user_config_dir,
)

USER_DICTIONARY_NAMES = ("dictionnaire.xlsx", "dictionnaire.csv", "dictionnaire.txt")


@dataclass(frozen=True)
class Settings:
    upstream: str
    """The Anthropic API; the other providers have their own fields below."""
    spacy_model: str
    entities: tuple[str, ...]
    allow_list: tuple[str, ...]
    score_threshold: float
    sentence_start: str
    on_binary: str  # "pass" | "block"
    demo: bool
    demo_model: str
    timeout: float
    allowed_origins: tuple[str, ...] = ("127.0.0.1", "localhost", "::1")
    upstream_openai: str = "https://api.openai.com"
    upstream_gemini: str = "https://generativelanguage.googleapis.com"
    sessions: bool = True
    session_ttl: float = 86400
    journal: bool = True
    llm: str | None = None
    llm_url: str = "http://127.0.0.1:11434"
    llm_on_failure: str = "block"
    restore_tools: frozenset[str] | None = frozenset()
    """Tools whose call arguments get real values back. Empty (the default): none, the
    model's tool calls keep labels. None: every tool."""
    cache_size: int = 4096
    max_chars: int = 1_000_000
    dictionaries: tuple[str, ...] = ()
    dictionary_capitalized: bool = False
    fingerprint: str = ""
    policy_sha256: str | None = None
    require_entities: tuple[str, ...] = ()
    level: str = "standard"
    min_level: str = "standard"

    @property
    def level_problem(self) -> str | None:
        """Why the chosen level cannot run here, or None. veilgate then refuses to mask
        rather than run a lower level quietly."""
        if LEVELS.index(self.level) < LEVELS.index(self.min_level):
            return f"level {self.level} is below the policy's minimum, {self.min_level}"
        if self.level == "standard+list" and not self.dictionaries:
            return "level standard+list needs a client list (the dictionary setting)"
        if self.level == "thorough" and not self.llm:
            return "level thorough needs a local model (the llm setting)"
        return None

    @classmethod
    def from_loaded(cls, loaded: Loaded) -> Settings:
        v = loaded.values
        dictionaries = list(v["dictionary"])
        if v["user_dictionary"]:
            folder = user_config_dir()
            dictionaries += [
                str(folder / n) for n in USER_DICTIONARY_NAMES if (folder / n).is_file()
            ]
        tools = v["restore_tools"]
        return cls(
            upstream=v["upstream"],
            upstream_openai=v["upstream_openai"],
            upstream_gemini=v["upstream_gemini"],
            spacy_model=v["spacy_model"],
            entities=v["entities"],
            allow_list=v["allow"],
            score_threshold=v["score_threshold"],
            sentence_start=v["sentence_start"],
            on_binary=v["on_binary"],
            demo=v["demo"],
            demo_model=v["demo_model"],
            timeout=v["timeout"],
            allowed_origins=v["allowed_origins"],
            sessions=v["sessions"],
            session_ttl=v["session_ttl"],
            journal=v["journal"],
            llm=v["llm"] or (DEFAULT_LLM if v["level"] == "thorough" else None),
            llm_url=v["llm_url"],
            llm_on_failure=v["llm_on_failure"],
            restore_tools=None if "*" in tools else frozenset(tools),
            cache_size=v["cache_size"],
            max_chars=v["max_chars"],
            dictionaries=tuple(dictionaries),
            dictionary_capitalized=v["dictionary_capitalized"],
            fingerprint=loaded.fingerprint,
            policy_sha256=loaded.policy_sha256,
            require_entities=loaded.require_entities,
            level=v["level"],
            min_level=loaded.min_level,
        )

    @classmethod
    def from_env(cls) -> Settings:
        """The effective settings: defaults, policy, user file, environment."""
        return cls.from_loaded(load())


def make_detector(settings: Settings):
    """The detector every entry point uses (proxy, MCP file tools, hooks), so that a
    setting or a dictionary applies everywhere at once."""
    from .detect import Detector
    from .dictionary import Dictionary

    dictionary = None
    if settings.dictionaries:
        dictionary = Dictionary.from_files(
            [Path(p) for p in settings.dictionaries], settings.dictionary_capitalized
        )
    return Detector(
        spacy_model=settings.spacy_model,
        entities=settings.entities,
        score_threshold=settings.score_threshold,
        allow_list=settings.allow_list,
        sentence_start=settings.sentence_start,
        llm=settings.llm,
        llm_url=settings.llm_url,
        cache_size=settings.cache_size,
        llm_on_failure=settings.llm_on_failure,
        dictionary=dictionary,
    )

"""Every veilgate setting, decided in one place.

Layers, lowest first:

1. built-in defaults;
2. the administrator's policy, for keys it sets without locking (a company default);
3. the user's `settings.toml`, in their veilgate folder;
4. environment variables (`VEILGATE_*`);
5. command-line flags;
6. the administrator's policy, for keys it locks: `key = { value = ..., locked = true }`.

The policy lives in a system folder a standard user cannot write. Its location is fixed
per platform and cannot be moved by the environment, so a locked key cannot be bypassed
from the employee's session. Without admin rights and device management, this protects
against mistakes, not against a determined employee.

This module imports nothing heavy: the hooks load it on every call.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sys
import tomllib
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path

try:
    __version__ = metadata.version("veilgate")
except metadata.PackageNotFoundError:  # frozen build without metadata
    __version__ = "unknown"

DEFAULT_ENTITIES = (
    "PERSON",
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "IBAN_CODE",
    "CREDIT_CARD",
    "IP_ADDRESS",
    "FR_NIR",
    "FR_SIRET",
    "FR_ADDRESS",
)
"""Masked by default. LOCATION and ORGANIZATION are available but opt-in: masking every
city or company name makes answers much less useful and rarely identifies a person."""

ALL_ENTITIES = (*DEFAULT_ENTITIES, "LOCATION", "ORGANIZATION")
SENTENCE_START_MODES = ("strict", "names", "loose")
LEVELS = ("standard", "standard+list", "thorough")
"""Detection levels, lowest first. `standard`: the rules and the French language model.
`standard+list`: the same, and a client list must be loaded. `thorough`: the same as
standard, plus a local model (`ollama:qwen3:8b` unless `llm` names another)."""
DEFAULT_LLM = "ollama:qwen3:8b"

DEFAULT_ALLOW = ("Claude", "Anthropic", "Claude Code", "Claude Desktop", "Cowork")
"""Words that are first names in the INSEE list but, next to an assistant, almost always
name the assistant ("ask Claude", ~/.claude). A full name ("Claude Martin") is still
masked: the allow list matches whole detected values only."""


POLICY_LINE = re.compile(r"([a-z_]+)\s*=\s*(.+)")
POLICY_INLINE = (
    re.compile(r"\{\s*value\s*=\s*(?P<value>.+?)\s*,\s*locked\s*=\s*(?:true|false)\s*\}"),
    re.compile(r"\{\s*locked\s*=\s*(?:true|false)\s*,\s*value\s*=\s*(?P<value>.+?)\s*\}"),
)


def _simple_policy_line(line: str) -> bool:
    """True when the Claude Code mod's reader (lockedKeys in register.ts) reads `line` the
    same way: `key = JSON value`, or `key = { value = JSON value, locked = bool }`."""
    m = POLICY_LINE.fullmatch(line)
    if not m:
        return False
    rest = m.group(2)
    for pattern in POLICY_INLINE:
        inline = pattern.fullmatch(rest)
        if inline:
            rest = inline.group("value")
            break
    try:
        json.loads(rest)
    except ValueError:
        return False
    return True


class SettingsError(ValueError):
    """A settings file or value veilgate refuses to start with."""


@dataclass(frozen=True)
class Key:
    name: str
    kind: str  # str | bool | int | float | list | paths
    default: object
    choices: tuple[str, ...] = ()
    help: str = ""

    @property
    def env(self) -> str:
        return "VEILGATE_" + self.name.upper()


KEYS: dict[str, Key] = {
    k.name: k
    for k in (
        Key("upstream", "str", "https://api.anthropic.com", help="the Anthropic API"),
        Key("upstream_openai", "str", "https://api.openai.com", help="the OpenAI-format API"),
        Key(
            "upstream_gemini",
            "str",
            "https://generativelanguage.googleapis.com",
            help="the Gemini API",
        ),
        Key("host", "str", "127.0.0.1", help="listen address"),
        Key("port", "int", 8787, help="listen port"),
        Key("level", "str", "standard", LEVELS, "detection level"),
        Key("entities", "list", DEFAULT_ENTITIES, ALL_ENTITIES, "types to mask"),
        Key("allow", "list", DEFAULT_ALLOW, help="values never masked"),
        Key("score_threshold", "float", 0.5, help="minimum detection confidence"),
        Key("sentence_start", "str", "names", SENTENCE_START_MODES),
        Key("on_binary", "str", "block", ("block", "pass"), "images and documents"),
        Key("spacy_model", "str", "fr_core_news_md"),
        Key("allowed_origins", "list", ("127.0.0.1", "localhost", "::1")),
        Key("dictionary", "paths", (), help="terms to mask always (.xlsx, .csv, .txt)"),
        Key("user_dictionary", "bool", True, help="count the user's own dictionary"),
        Key("dictionary_capitalized", "bool", False),
        Key("llm", "str", "", help="local model, e.g. ollama:qwen3:8b"),
        Key("llm_url", "str", "http://127.0.0.1:11434"),
        Key("llm_on_failure", "str", "block", ("block", "rules")),
        Key("sessions", "bool", True, help="session API for the integrations"),
        Key("session_ttl", "float", 86400.0, help="idle seconds before a session is dropped"),
        Key("journal", "bool", True, help="keep label tables, encrypted, across restarts"),
        Key("restore_tools", "list", (), help="tools whose arguments get real values"),
        Key("cache_size", "int", 4096),
        Key("max_chars", "int", 1_000_000),
        Key("timeout", "float", 600.0, help="seconds to wait for the upstream API"),
        Key("demo", "bool", False, help="serve the demo page"),
        Key("demo_model", "str", "claude-haiku-5-5"),
        Key("url", "str", "http://127.0.0.1:8787", help="where clients reach the server"),
        Key("allow_off", "bool", False, help="the employee may switch the Claude Code mod off"),
        Key("allow_shell", "bool", False, help="the Cowork hook allows shell commands"),
        Key("roots", "paths", (), help="folders the Cowork file tools may open"),
        Key("session", "str", "veilgate-cli-default", help="session of mask/unmask/clip"),
    )
}

POLICY_ONLY = {
    "require_entities": Key("require_entities", "list", (), ALL_ENTITIES),
    "min_level": Key("min_level", "str", "standard", LEVELS),
}
"""Policy keys that are not settings: the floor `/healthz` checks."""


def policy_path() -> Path:
    """The administrator's policy file. Fixed per platform, never from the environment."""
    if sys.platform == "win32":
        # shortcut: assumes the system drive is C:, read the known folder if that fails.
        return Path(r"C:\ProgramData\veilgate\policy.toml")
    if sys.platform == "darwin":
        return Path("/Library/Application Support/veilgate/policy.toml")
    return Path("/etc/veilgate/policy.toml")


def user_config_dir() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return Path(base).expanduser() / "veilgate"


def user_settings_path() -> Path:
    return user_config_dir() / "settings.toml"


def token_path() -> Path:
    return user_config_dir() / "token"


def read_token() -> str | None:
    """The secret every /veil/* call carries, or None when it was never created."""
    try:
        return token_path().read_text(encoding="ascii").strip() or None
    except (FileNotFoundError, UnicodeDecodeError):
        return None


def ensure_token() -> str:
    """Create the session API's secret if missing (32 random bytes, hex), readable by the
    user only, and return it. An existing secret is kept, so running clients keep working."""
    path = token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        # O_EXCL: two processes starting together cannot overwrite each other's secret.
        # shortcut: the mode is ignored on Windows, where %APPDATA% is already per-user.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        token = read_token()
        if token is None:
            raise SettingsError(f"{path} exists but holds no token; delete it") from None
        return token
    token = secrets.token_hex(32)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(token + "\n")
    return token


# --- values -------------------------------------------------------------------------


def from_text(key: Key, raw: str) -> object:
    """A value as written in an environment variable or on `veilgate config set`."""
    raw = raw.strip()
    try:
        if key.kind == "bool":
            low = raw.lower()
            if low in ("1", "true", "yes", "on"):
                return True
            if low in ("0", "false", "no", "off", ""):
                return False
            raise ValueError
        if key.kind == "int":
            return int(raw)
        if key.kind == "float":
            return float(raw)
        if key.kind == "list":
            return tuple(x.strip() for x in raw.split(",") if x.strip())
        if key.kind == "paths":
            return tuple(x for x in raw.split(os.pathsep) if x)
        return raw
    except ValueError:
        raise SettingsError(f"{key.env}: {raw!r} is not a valid {key.kind}") from None


def from_toml(key: Key, value: object, where: str) -> object:
    """A value as read from a TOML file, type-checked."""
    ok = {
        "bool": isinstance(value, bool),
        "int": isinstance(value, int) and not isinstance(value, bool),
        "float": isinstance(value, int | float) and not isinstance(value, bool),
        "str": isinstance(value, str),
        "list": isinstance(value, list) and all(isinstance(x, str) for x in value),
        "paths": isinstance(value, list) and all(isinstance(x, str) for x in value),
    }[key.kind]
    if not ok:
        raise SettingsError(f"{where}: {key.name} must be a {key.kind}, not {value!r}")
    if key.kind in ("list", "paths"):
        return tuple(value)
    if key.kind == "float":
        return float(value)
    return value


def check(key: Key, value: object, where: str) -> object:
    if key.choices:
        items = value if isinstance(value, tuple) else (value,)
        bad = [x for x in items if x not in key.choices]
        if bad:
            raise SettingsError(f"{where}: {key.name} cannot be {bad}; one of {key.choices}")
    if key.name in ("upstream", "upstream_openai", "upstream_gemini", "url", "llm_url"):
        value = str(value).rstrip("/")
    return value


def to_toml(value: object) -> str:
    """One TOML value. JSON strings, numbers, booleans and arrays are valid TOML."""
    if isinstance(value, tuple):
        value = list(value)
    return json.dumps(value, ensure_ascii=False)


# --- files --------------------------------------------------------------------------


def _read_toml(path: Path, label: str) -> tuple[dict, bytes] | None:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise SettingsError(f"{label} {path} cannot be read: {exc}") from None
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise SettingsError(f"{label} {path} is saved as UTF-16; save it as UTF-8")
    try:  # Notepad and Windows PowerShell put a byte order mark before UTF-8 text
        return tomllib.loads(data.decode("utf-8-sig")), data
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise SettingsError(f"{label} {path} is not valid TOML: {exc}") from None


def _read_policy(path: Path) -> tuple[dict[str, object], set[str], bytes] | None:
    """Values, locked names and raw bytes. Only flat `key = value` or
    `key = { value = ..., locked = true|false }` lines: anything else is refused, so a
    client that reads the same file with a simpler parser cannot miss a lock."""
    read = _read_toml(path, "Policy file")
    if read is None:
        return None
    doc, raw = read
    values: dict[str, object] = {}
    locked: set[str] = set()
    where = f"policy {path}"
    for number, line in enumerate(raw.decode("utf-8-sig").splitlines(), 1):
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and not _simple_policy_line(stripped):
            raise SettingsError(
                f"{where}, line {number}: write one `key = value` or "
                '`key = { value = ..., locked = true }` per line, with "double quotes" and '
                "no comment after the value (no [sections], dotted keys or values spread "
                "over several lines)"
            )
    for name, item in doc.items():
        key = KEYS.get(name) or POLICY_ONLY.get(name)
        if key is None:
            raise SettingsError(f"{where}: unknown key {name!r}")
        if isinstance(item, dict):
            if set(item) - {"value", "locked"} or "value" not in item:
                raise SettingsError(f"{where}: {name} must be {{ value = ..., locked = ... }}")
            if not isinstance(item.get("locked", False), bool):
                raise SettingsError(f"{where}: {name}.locked must be true or false")
            if item.get("locked", False):
                locked.add(name)
            item = item["value"]
        values[name] = check(key, from_toml(key, item, where), where)
    return values, locked, raw


def _read_user(path: Path) -> dict[str, object]:
    read = _read_toml(path, "Settings file")
    if read is None:
        return {}
    doc, _ = read
    where = f"settings {path}"
    out = {}
    for name, item in doc.items():
        key = KEYS.get(name)
        if key is None:
            raise SettingsError(f"{where}: unknown key {name!r}")
        out[name] = check(key, from_toml(key, item, where), where)
    return out


# --- loading ------------------------------------------------------------------------


@dataclass(frozen=True)
class Loaded:
    values: dict[str, object]
    sources: dict[str, str]
    locked: frozenset[str] = frozenset()
    policy_file: Path | None = None
    policy_sha256: str | None = None
    require_entities: tuple[str, ...] = ()
    min_level: str = "standard"
    ignored: tuple[str, ...] = field(default=())
    """Command-line flags that lost to a locked key, to warn about."""

    def __getitem__(self, name: str) -> object:
        return self.values[name]

    @property
    def fingerprint(self) -> str:
        """SHA-256 of the effective settings, the version and the policy file."""
        blob = json.dumps(
            {
                "values": {k: to_toml(v) for k, v in sorted(self.values.items())},
                "version": __version__,
                "policy": self.policy_sha256,
            },
            sort_keys=True,
        )
        return hashlib.sha256(blob.encode()).hexdigest()


def load(
    flags: dict[str, object] | None = None,
    *,
    policy: Path | None = None,
    user: Path | None = None,
    environ: dict[str, str] | None = None,
) -> Loaded:
    """The effective settings. `flags` holds command-line values (None = not given).
    `policy`, `user` and `environ` exist for tests; the policy path is never read from
    the environment."""
    environ = os.environ if environ is None else environ
    values = {name: key.default for name, key in KEYS.items()}
    sources = dict.fromkeys(KEYS, "default")

    pol = _read_policy(policy or policy_path())
    pvalues, locked, praw = pol if pol else ({}, set(), b"")

    def put(name: str, value: object, source: str) -> None:
        if name in locked:
            return
        values[name] = value
        sources[name] = source

    for name, value in pvalues.items():
        if name in KEYS:
            put(name, value, "policy")
    for name, value in _read_user(user or user_settings_path()).items():
        put(name, value, "user settings")
    for name, key in KEYS.items():
        if key.env in environ:
            put(name, check(key, from_text(key, environ[key.env]), key.env), "environment")
    ignored = []
    for name, value in (flags or {}).items():
        if value is None:
            continue
        if name in locked:
            ignored.append(name)
        put(name, check(KEYS[name], value, f"--{name}"), "command line")
    for name in locked:
        if name in KEYS:
            values[name] = pvalues[name]
            sources[name] = "policy (locked)"
    min_level = pvalues.get("min_level", "standard")
    if LEVELS.index(values["level"]) < LEVELS.index(min_level):
        values["level"] = min_level  # an employee may only go higher than the floor
        sources["level"] = "policy (minimum)"

    return Loaded(
        values=values,
        sources=sources,
        locked=frozenset(locked),
        policy_file=(policy or policy_path()) if pol else None,
        policy_sha256=hashlib.sha256(praw).hexdigest() if pol else None,
        require_entities=tuple(pvalues.get("require_entities", ())),
        min_level=min_level,
        ignored=tuple(ignored),
    )


def set_user_value(name: str, raw: str, *, policy: Path | None = None, user: Path | None = None):
    """`veilgate config set`: validate, refuse a locked key, write the user's file, and
    read it back. Returns the path written."""
    key = KEYS.get(name)
    if key is None:
        raise SettingsError(f"unknown setting {name!r}; see `veilgate config explain`")
    pol = _read_policy(policy or policy_path())
    if pol and name in pol[1]:
        raise SettingsError(
            f"{name} is locked by your administrator's policy ({policy or policy_path()})"
        )
    value = check(key, from_text(key, raw), name)
    path = user or user_settings_path()
    current = _read_user(path)
    current[name] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(f"{k} = {to_toml(v)}\n" for k, v in sorted(current.items()))
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    if _read_user(path).get(name) != value:
        raise SettingsError(f"{path} did not read back as written")
    return path


def explain(loaded: Loaded) -> str:
    lines = []
    if loaded.policy_file:
        lines.append(f"policy: {loaded.policy_file} (sha256 {loaded.policy_sha256[:12]}…)")
    else:
        lines.append(f"policy: none ({policy_path()} absent)")
    lines.append(f"user settings: {user_settings_path()}")
    lines.append(f"fingerprint: {loaded.fingerprint}")
    lines.append("")
    width = max(map(len, KEYS))
    for name in KEYS:
        value = loaded.values[name]
        shown = ",".join(value) if isinstance(value, tuple) else value
        lines.append(f"{name:<{width}}  {shown!s:<40}  {loaded.sources[name]}")
    if loaded.require_entities:
        lines.append(f"\npolicy requires: {', '.join(loaded.require_entities)}")
    if loaded.min_level != "standard":
        lines.append(f"policy minimum level: {loaded.min_level}")
    return "\n".join(lines)

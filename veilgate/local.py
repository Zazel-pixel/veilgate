"""The running server, seen from this computer: is it up, start it, check the whole setup.

    veilgate start      start the server in the background if it is not running
    veilgate doctor     check every part of the installation and say what to do

Standard library only: the tray icon and the keyboard shortcuts load this on every use.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

START_TIMEOUT = 60.0
"""Seconds to wait for a started server: loading the language model takes about 10 s on an
office laptop, more right after sign-in."""


def health(url: str, timeout: float = 5.0) -> dict | None:
    """What /healthz answers, a degraded server's report included; None when nothing does."""
    try:
        with urllib.request.urlopen(f"{url}/healthz", timeout=timeout) as resp:
            report = json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            report = json.load(exc)
        except ValueError:
            return None
    except (OSError, ValueError):
        return None
    return report if isinstance(report, dict) and "status" in report else None


def is_local(url: str) -> bool:
    return urlsplit(url).hostname in ("127.0.0.1", "localhost", "::1")


def spawn(args: list[str]) -> subprocess.Popen:
    """Start a veilgate command that outlives this process and shows no window."""
    from .setup import command

    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    options: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "env": env,
        "cwd": str(Path.home()),  # never keep the caller's folder in use
    }
    cmd = [*command(), *args]
    if sys.platform != "win32":
        return subprocess.Popen(cmd, start_new_session=True, **options)
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        # Out of the caller's job: a terminal or an app may end its whole job on exit.
        return subprocess.Popen(cmd, creationflags=flags | 0x01000000, **options)
    except PermissionError:  # the job does not allow leaving it
        return subprocess.Popen(cmd, creationflags=flags, **options)


def start(url: str, timeout: float = START_TIMEOUT) -> dict | None:
    """The server's health, after starting it if nothing answered. None if it never came."""
    report = health(url)
    if report is not None or not is_local(url):
        return report
    process = spawn(["serve"])
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.5)
        report = health(url, timeout=10)
        if report is not None:
            return report
        # It stopped at once (bad settings), and no other copy took the port.
        if process.poll() is not None:
            time.sleep(1)
            return health(url)
    return None


# --- doctor -----------------------------------------------------------------------------


def _same_text(a: Path, b: Path) -> bool:
    try:
        return a.read_bytes() == b.read_bytes()
    except OSError:
        return False


def diagnose() -> list[tuple[str, str]]:
    """(state, sentence) for each part. States: ok, warn, fail."""
    from . import setup
    from .settings import SettingsError, __version__, load, read_token, token_path

    out: list[tuple[str, str]] = [("ok", f"veilgate {__version__}")]

    def say(ok: bool, good: str, bad: str, state: str = "fail") -> bool:
        out.append(("ok", good) if ok else (state, bad))
        return ok

    try:
        loaded = load()
    except SettingsError as exc:
        out.append(("fail", f"Settings: {exc}. Fix that file, then run `veilgate start`."))
        return out
    policy = f"policy {loaded.policy_file}" if loaded.policy_file else "no administrator policy"
    out.append(("ok", f"Settings are valid ({policy})"))
    url = loaded["url"]

    report = health(url)
    running = say(
        report is not None,
        f"The server answers at {url}",
        f"No server at {url}. Run `veilgate start`.",
    )
    if report is not None:
        problems = "; ".join(map(str, report.get("problems", []))) or "unknown reason"
        say(
            report["status"] == "ok",
            f"Detection works (level {report.get('level')})",
            f"The server is degraded, so nothing is sent: {problems}",
        )
        say(
            report.get("version") == __version__,
            "The server runs this version",
            f"The server runs version {report.get('version')}. "
            "Run `veilgate stop`, then `veilgate start`.",
        )
        say(
            report.get("policy_sha256") == loaded.policy_sha256,
            "The server applies the current policy",
            "The policy changed since the server started. Run `veilgate stop`, then "
            "`veilgate start`.",
        )
        journal = str(report.get("journal", ""))
        if journal.startswith("off ("):
            out.append(("warn", f"Conversations do not survive a restart: journal {journal}"))

    token = say(read_token() is not None, "The token file is there", f"No token in {token_path()}")
    if token and running:
        try:
            masked = _call(url, "Écris à Paul Girard (paul.girard@exemple.fr).")
            say(
                masked == "Écris à <PERSON_1> (<EMAIL_1>).",
                "A test sentence comes back masked",
                "The test sentence was not masked as expected",
            )
        except (OSError, ValueError, KeyError) as exc:
            out.append(("fail", f"Masking a test sentence failed ({exc.__class__.__name__})"))

    from .config import Settings

    for name in Settings.from_loaded(loaded).dictionaries:
        try:
            from .dictionary import load as load_dictionary

            count = len(load_dictionary(Path(name)))
            say(
                count > 0,
                f"Dictionary {name}: {count} term(s)",
                f"Dictionary {name} gives no term: its first row must name the columns, as in "
                "the template",
                "warn",
            )
        except Exception as exc:  # noqa: BLE001 - whatever the file does wrong, say so
            out.append(("fail", f"Dictionary {name} cannot be read ({exc.__class__.__name__})"))

    entry = setup.autostart_entry()
    say(entry is not None, "Starts at login", "Does not start at login", "warn")

    source, target = setup.mod_source(), setup.mod_target()
    if not target.exists():
        out.append(("warn", "The Claude Code add-on is not installed. Run `veilgate setup`."))
    else:
        current = source is None or all(_same_text(source / n, target / n) for n in setup.MOD_FILES)
        say(current, "The Claude Code add-on is up to date", "The Claude Code add-on is from "
            "another version. Run `veilgate setup`.")  # fmt: skip
        say(
            setup.mod_declared(),
            "Claude Code is told to load the add-on",
            f"{setup.claude_code_settings()} does not name the add-on. Run `veilgate setup`.",
        )
        say(
            setup.guard_declared(),
            "Claude Code blocks prompts if the add-on does not run",
            f"If a Claude update stopped the add-on, prompts would leave in clear: "
            f"{setup.claude_code_settings()} lacks veilgate's hook or turns hooks off. "
            "Run `veilgate setup`.",
        )
    if setup.desktop_registered():
        out.append(
            (
                "warn",
                "Cowork has veilgate's file tools. They protect the folder only once your "
                "administrator has turned off Cowork's own",
            )
        )
    if sys.platform == "win32":
        from . import tray

        say(tray.find() is not None, "The icon and the keyboard shortcuts are active",
            "The icon near the clock is not running: Ctrl+Alt+M and Ctrl+Alt+R do nothing. "
            "Open veilgate from the Start menu.", "warn")  # fmt: skip
    return out


def _call(url: str, text: str) -> str:
    """Mask one sentence in a session of its own, then drop that session."""
    from .settings import read_token

    session = "doctor-" + os.urandom(6).hex()
    headers = {"content-type": "application/json", "x-veilgate-token": read_token() or ""}
    body = json.dumps({"session": session, "texts": [text]}).encode()
    request = urllib.request.Request(f"{url}/veil/mask", data=body, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=60) as resp:
        masked = json.load(resp)["texts"][0]
    drop = urllib.request.Request(f"{url}/veil/session/{session}", headers=headers, method="DELETE")
    with contextlib.suppress(OSError), urllib.request.urlopen(drop, timeout=5):
        pass
    return masked


def doctor_report() -> tuple[str, bool]:
    found = diagnose()
    lines = [f"[{state:^4}] {text}" for state, text in found]
    failed = any(state == "fail" for state, _ in found)
    lines.append("")
    lines.append("Something needs fixing, see [fail] above." if failed else "No blocking problem.")
    return "\n".join(lines), not failed


# --- masking and restoring through the server ---------------------------------------------


class ServerError(Exception):
    """The server did not do it. The message holds no personal data."""


def call(url: str, route: str, session: str, texts: list[str]) -> dict:
    """One call to the session API, starting the server first if it is not running."""
    from .settings import read_token, token_path

    if start(url) is None:
        raise ServerError(f"no server at {url}, and it did not start. Run: veilgate doctor")
    token = read_token()
    if token is None:
        raise ServerError(f"no token in {token_path()}. Run: veilgate doctor")
    req = urllib.request.Request(
        f"{url}{route}",
        data=json.dumps({"session": session, "texts": texts}).encode(),
        headers={"content-type": "application/json", "x-veilgate-token": token},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        raise ServerError(f"the server at {url} refused the call (HTTP {exc.code}).") from exc
    except OSError as exc:
        raise ServerError(f"the server at {url} did not answer.") from exc


def forget(url: str, session: str) -> None:
    """Drop a session's label table: its labels can never be restored again."""
    from .settings import read_token

    req = urllib.request.Request(
        f"{url}/veil/session/{session}",
        headers={"x-veilgate-token": read_token() or ""},
        method="DELETE",
    )
    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
    except OSError as exc:
        raise ServerError(f"the server at {url} did not answer.") from exc


LABEL = r"<[A-Z]+_\d{1,4}>"


def labels(text: str) -> int:
    """How many different labels a text holds."""
    return len(set(re.findall(LABEL, text)))


def free_name(folder: Path, stem: str, suffix: str) -> Path:
    """A file name that does not exist yet: nothing is ever overwritten."""
    target, n = folder / f"{stem}{suffix}", 2
    while target.exists():
        target, n = folder / f"{stem} ({n}){suffix}", n + 1
    return target


def mask_file(url: str, session: str, path: Path) -> tuple[Path, str]:
    """Write a masked text copy next to `path`, its name masked too, and return both. A
    file is read before its name is masked, so that a surname in the name is known."""
    from . import files

    text = files.read(path).text
    masked = call(url, "/veil/mask", session, [text])["texts"][0]
    stem = call(url, "/veil/mask", session, [path.stem])["texts"][0]
    stem = stem.replace("<", "").replace(">", "")  # not allowed in a Windows file name
    suffix = ".csv" if path.suffix.lower() == ".csv" else ".txt"
    target = free_name(path.parent, f"{stem} (masked)", suffix)
    target.write_bytes(masked.encode("utf-8-sig" if os.name == "nt" else "utf-8"))
    return target, masked


def unmask_file(url: str, session: str, path: Path) -> tuple[Path, str]:
    """Write a copy with the real values next to `path`."""
    from . import files

    file = files.read(path)
    restored = call(url, "/veil/unmask", session, [file.text])["texts"][0]
    stem = path.stem.removesuffix(" (masked)")
    suffix = path.suffix if file.editable else ".txt"
    target = free_name(path.parent, f"{stem} (restored)", suffix)
    target.write_bytes(file.encode(restored) if file.editable else restored.encode("utf-8-sig"))
    return target, restored

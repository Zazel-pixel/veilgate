"""Command hooks (Claude Code / Cowork settings hooks), read on stdin, answered on stdout.

    veilgate hook prompt   UserPromptSubmit: block a typed prompt holding personal data
    veilgate hook tool     PreToolUse: deny built-in file and shell tools
    veilgate hook addon    UserPromptSubmit: block a prompt the Claude Code add-on did not see

`addon` is declared by `veilgate setup` in Claude Code's own settings, apart from the add-on.
A Claude update that no longer loads the add-on would otherwise send prompts in clear.
The add-on leaves a mark for each prompt, just before Claude Code runs this hook; the hook
uses the mark up. No mark, no prompt. It proves that the add-on is loaded and running in this
session, not that every part of it still works.

The first two are a second line of defense for Cowork, where the first is administrative: built-in
file tools turned off, veilgate's MCP file tools pushed instead. Reports from 2026 say
Cowork did not always run plugin hooks, so nothing may rely on them alone.

A typed prompt is blocked rather than rewritten: settings hooks cannot rewrite a prompt,
and a masked version would carry labels from another table than the file tools' one. The
employee is told to put the data in a file of the shared folder, which Claude then reads
through veilgate.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

BUILTIN_FILE_TOOLS = {"Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "Glob", "Grep"}

KIND = {
    "PERSON": "noms de personnes",
    "EMAIL_ADDRESS": "adresses e-mail",
    "PHONE_NUMBER": "numéros de téléphone",
    "IBAN_CODE": "IBAN",
    "CREDIT_CARD": "numéros de carte",
    "IP_ADDRESS": "adresses IP",
    "FR_NIR": "numéros de sécurité sociale",
    "FR_SIRET": "numéros SIRET",
    "FR_ADDRESS": "adresses postales",
}


def _entities_via_server(text: str) -> Counter[str] | None:
    """Kinds of personal data found by the running server, or None if it does not answer."""
    from .settings import load, read_token

    url, token = load()["url"], read_token()
    if token is None:  # no server was ever started for this user: check in process
        return None
    session = "hook-check-" + os.urandom(6).hex()
    req = urllib.request.Request(
        f"{url}/veil/mask",
        data=json.dumps({"session": session, "texts": [text]}).encode(),
        headers={"content-type": "application/json", "x-veilgate-token": token},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            masked = json.load(resp)["texts"][0]
        drop = urllib.request.Request(
            f"{url}/veil/session/{session}", method="DELETE", headers={"x-veilgate-token": token}
        )
        urllib.request.urlopen(drop, timeout=5)
    except (urllib.error.URLError, OSError, KeyError, ValueError):
        return None
    from .pseudonymize import TOKEN_LABEL, TOKEN_RE

    by_label = {v: k for k, v in TOKEN_LABEL.items()}
    return Counter(by_label.get(m["label"].upper(), "PERSON") for m in TOKEN_RE.finditer(masked))


def _entities_in_process(text: str) -> Counter[str]:
    from .config import Settings, make_detector

    det = make_detector(Settings.from_env())
    return Counter(span.entity for span in det.detect(text))


def check_prompt(payload: dict) -> dict | None:
    text = payload.get("prompt") or ""
    if not text.strip():
        return None
    try:
        found = _entities_via_server(text)
        if found is None:
            found = _entities_in_process(text)
    except Exception:  # noqa: BLE001 - any failure: refuse, never pass unchecked
        return {
            "decision": "block",
            "reason": "veilgate n'a pas pu vérifier ce message, il n'a pas été envoyé.",
        }
    if not found:
        return None
    kinds = ", ".join(KIND.get(k, k) for k in sorted(found))
    return {
        "decision": "block",
        "reason": (
            f"Message non envoyé : il contient des données personnelles ({kinds}). "
            "Mettez-les dans un fichier du dossier partagé et demandez à Claude de le lire : "
            "veilgate les lui montrera masquées. Votre texte n'a pas été transmis."
        ),
    }


def check_tool(payload: dict) -> dict | None:
    from .settings import SettingsError, load

    tool = payload.get("tool_name", "")
    try:
        shell_allowed = load()["allow_shell"]
    except SettingsError:  # a broken settings or policy file: refuse, never allow by default
        shell_allowed = False
    if tool in BUILTIN_FILE_TOOLS or (tool == "Bash" and not shell_allowed):
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": (
                    f"{tool} is disabled by veilgate. Use veil_read, veil_write, veil_edit, "
                    "veil_list and veil_search, which keep personal data out of the chat."
                ),
            }
        }
    return None


MARK_SECONDS = 120  # other add-ons may work between the mark and this hook
NOT_PROTECTED = (
    "Message non envoyé : le module veilgate ne s'est pas chargé dans cette session, il "
    "serait parti en clair. Redémarrez Claude Code ; si cela continue après une mise à jour "
    "de Claude, mettez veilgate à jour.\n"
    "Not sent: the veilgate add-on is not running in this session. Restart Claude Code; if "
    "this goes on after a Claude update, update veilgate."
)


def marks_folder() -> Path:
    from .settings import user_config_dir

    return user_config_dir() / "alive"


def check_addon(payload: object) -> dict | None:
    refused = {"decision": "block", "reason": NOT_PROTECTED}
    if not isinstance(payload, dict):
        return refused
    session = str(payload.get("session_id") or "")
    if not re.fullmatch(r"[A-Za-z0-9-]{1,100}", session):
        return refused
    try:
        marks = list(marks_folder().iterdir())
    except OSError:
        return refused
    seen = False
    for mark in marks:
        try:
            old = abs(time.time() - mark.stat().st_mtime) > MARK_SECONDS
            if old:
                mark.unlink()
            elif not seen and mark.name.startswith(session + "."):
                mark.unlink()  # one mark, one prompt: a mark left behind protects nothing
                seen = True
        except OSError:  # another prompt took it
            continue
    return None if seen else refused


def main(event: str) -> None:
    try:
        # Bytes: Windows would decode Claude's UTF-8 with its own code page.
        payload = json.loads(sys.stdin.buffer.read())
    except ValueError:
        payload = {}
    answer = {"prompt": check_prompt, "tool": check_tool, "addon": check_addon}[event](payload)
    if answer:
        json.dump(answer, sys.stdout)

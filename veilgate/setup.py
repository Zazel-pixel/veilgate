"""Per-user setup, no admin rights: what an installer runs after unpacking veilgate.

    veilgate setup --root ~/Documents/Clients     start at login, wire Claude Desktop
    veilgate setup --remove                         undo both (your dictionary stays)
    veilgate setup --dry-run                        show what would change, change nothing

- Starts at login: on Windows the icon near the clock, which runs the server (a per-user
  Run key); elsewhere the server itself, a LaunchAgent on macOS, a
  systemd user service (or an autostart entry) on Linux.
- Registers veilgate's MCP file tools in Claude Desktop's configuration, for Cowork, with
  the folders given by --root. The configuration is backed up once before any change.
- Installs the Claude Code add-on: copies it to the user's veilgate folder and names that
  folder in `CLAUDE_CODE_PLUGIN_DIRS`, in the `env` block of Claude Code's user settings
  (`~/.claude/settings.json`), which every Claude Code session reads at start, the desktop
  app's included. The settings file is backed up once before any change.
- Puts a dictionary template in the user's veilgate folder if there is none yet.
"""

from __future__ import annotations

import contextlib
import json
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from .settings import user_config_dir

LABEL = "fr.veilgate.server"
BACKUP_SUFFIX = ".avant-veilgate"


def system() -> str:
    return {"Windows": "windows", "Darwin": "macos"}.get(platform.system(), "linux")


def home() -> Path:
    return Path(os.environ.get("USERPROFILE") or os.environ.get("HOME") or "~").expanduser()


def command() -> list[str]:
    """How to start veilgate: the frozen executable, the installed command, or Python."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        server = exe.with_name("veilgate-server.exe")  # Windows: the build without console
        return [str(server if server.exists() else exe)]
    found = shutil.which("veilgate")
    return [found] if found else [sys.executable, "-m", "veilgate"]


def read_json(path: Path) -> dict:
    """An app's settings file. Raises ValueError on one veilgate must not rewrite."""
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig") or "{}")  # Notepad adds a BOM
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    return data


def claude_desktop_config() -> Path:
    if system() == "windows":
        return (
            Path(os.environ.get("APPDATA", home() / "AppData/Roaming"))
            / "Claude"
            / ("claude_desktop_config.json")
        )
    if system() == "macos":
        return home() / "Library/Application Support/Claude/claude_desktop_config.json"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or home() / ".config")
    return base / "Claude" / "claude_desktop_config.json"


@dataclass
class Plan:
    """What setup will do; `dry_run` prints it and stops there."""

    steps: list[str] = field(default_factory=list)
    failed: bool = False

    def say(self, text: str) -> None:
        self.steps.append(text)
        print(f"- {text}")


# --- start at login ------------------------------------------------------------------------


def _linux_unit() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or home() / ".config")
    return base / "systemd" / "user" / "veilgate.service"


def _linux_autostart() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or home() / ".config")
    return base / "autostart" / "veilgate.desktop"


def _mac_agent() -> Path:
    return home() / "Library/LaunchAgents" / f"{LABEL}.plist"


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_entry() -> str | None:
    """What starts veilgate at login, None when nothing does."""
    if system() == "windows":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                return str(winreg.QueryValueEx(key, "veilgate")[0])
        except OSError:
            return None
    places = [_mac_agent()] if system() == "macos" else [_linux_unit(), _linux_autostart()]
    return next((str(p) for p in places if p.exists()), None)


def autostart(plan: Plan, dry_run: bool, remove: bool = False) -> None:
    os_name = system()
    cmd = command() + ["tray" if os_name == "windows" else "serve"]
    if os_name == "windows":
        plan.say(("Remove" if remove else "Add") + r" HKCU\...\Run\veilgate (start at login)")
        if dry_run:
            return
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            RUN_KEY,
            0,
            winreg.KEY_SET_VALUE,
        )
        with key:
            if remove:
                with contextlib.suppress(FileNotFoundError):
                    winreg.DeleteValue(key, "veilgate")
            else:
                value = subprocess.list2cmdline(cmd)
                winreg.SetValueEx(key, "veilgate", 0, winreg.REG_SZ, value)
        return

    if os_name == "macos":
        agent = _mac_agent()
        plan.say(("Remove " if remove else "Write ") + str(agent) + " (LaunchAgent)")
        if dry_run:
            return
        uid = str(os.getuid())
        subprocess.run(["launchctl", "bootout", f"gui/{uid}", str(agent)], capture_output=True)
        if remove:
            agent.unlink(missing_ok=True)
            return
        agent.parent.mkdir(parents=True, exist_ok=True)
        logs = user_config_dir() / "veilgate.log"
        args = "".join(f"<string>{c}</string>" for c in cmd)
        agent.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
            '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            '<plist version="1.0"><dict>'
            f"<key>Label</key><string>{LABEL}</string>"
            f"<key>ProgramArguments</key><array>{args}</array>"
            "<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>"
            f"<key>StandardErrorPath</key><string>{logs}</string>"
            "</dict></plist>\n",
            encoding="utf-8",
        )
        subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(agent)], capture_output=True)
        return

    unit, desktop = _linux_unit(), _linux_autostart()
    has_systemd = shutil.which("systemctl") is not None
    target = unit if has_systemd else desktop
    plan.say(("Remove " if remove else "Write ") + str(target))
    if dry_run:
        return
    if remove:
        if has_systemd:
            subprocess.run(["systemctl", "--user", "disable", "--now", "veilgate.service"],
                           capture_output=True)  # fmt: skip
        unit.unlink(missing_ok=True)
        desktop.unlink(missing_ok=True)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    exec_line = " ".join(f'"{c}"' if " " in c else c for c in cmd)
    if has_systemd:
        unit.write_text(
            "[Unit]\nDescription=veilgate privacy filter\n\n"
            f"[Service]\nExecStart={exec_line}\nRestart=on-failure\n\n"
            "[Install]\nWantedBy=default.target\n",
            encoding="utf-8",
        )
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
        subprocess.run(["systemctl", "--user", "enable", "--now", "veilgate.service"],
                       capture_output=True)  # fmt: skip
    else:
        desktop.write_text(
            f"[Desktop Entry]\nType=Application\nName=veilgate\nExec={exec_line}\n"
            "X-GNOME-Autostart-enabled=true\nNoDisplay=true\n",
            encoding="utf-8",
        )


# --- Claude Desktop (Cowork) ---------------------------------------------------------------


def claude_desktop(plan: Plan, roots: list[str], dry_run: bool, remove: bool = False) -> None:
    path = claude_desktop_config()
    if not path.exists() and remove:
        return
    data = read_json(path)
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError("mcpServers is not an object")
    if remove:
        if "veilgate" not in servers:
            return
        plan.say(f"Remove the veilgate MCP server from {path}")
        servers.pop("veilgate")
    else:
        if not roots:
            plan.say("Skip Claude Desktop: no --root folder given for Cowork")
            return
        cmd = command()
        entry = {"command": cmd[0], "args": [*cmd[1:], "mcp"]}
        entry["env"] = {"VEILGATE_ROOTS": os.pathsep.join(str(Path(r).expanduser()) for r in roots)}
        plan.say(f"Register veilgate's file tools in {path} for {', '.join(roots)}")
        servers["veilgate"] = entry
    if dry_run:
        return
    backup = path.with_name(path.name + BACKUP_SUFFIX)
    if path.exists() and not backup.exists():
        shutil.copy2(path, backup)
        plan.say(f"Backed up the previous configuration to {backup}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def desktop_registered() -> bool:
    try:
        return "veilgate" in read_json(claude_desktop_config()).get("mcpServers", {})
    except (ValueError, OSError, TypeError):
        return False


# --- Claude Code add-on ----------------------------------------------------------------------

MOD_FILES = (".claude-plugin/plugin.json", "hooks/hooks.json", "hooks/register.ts")


def mod_source() -> Path | None:
    """The add-on shipped with this copy of veilgate: next to the frozen executable, or in
    the repository's integrations folder when run from source."""
    candidates = [Path(__file__).resolve().parents[1] / "integrations" / "claude-code-mod"]
    if getattr(sys, "frozen", False):
        candidates.insert(0, Path(getattr(sys, "_MEIPASS", "")) / "claude-code-mod")
    return next((c for c in candidates if (c / MOD_FILES[0]).is_file()), None)


def mod_target() -> Path:
    return user_config_dir() / "claude-code-mod"


def claude_code_settings() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(base).expanduser() if base else home() / ".claude") / "settings.json"


def mod_declared() -> bool:
    try:
        dirs = read_json(claude_code_settings()).get("env", {}).get("CLAUDE_CODE_PLUGIN_DIRS", "")
    except (ValueError, OSError, AttributeError):
        return False
    return str(mod_target()) in dirs.split(os.pathsep)


def command_file() -> Path:
    """How the add-on starts the server when it finds none: `{"command": [...]}`."""
    return user_config_dir() / "command.json"


GUARD = ["hook", "addon"]


def guard_entry() -> dict:
    """The hook that blocks a prompt when the add-on did not run (see hooks.py). Without a
    shell, so no quoting; blocking too when veilgate itself fails, hangs or is missing."""
    program, *args = command()
    if args:  # `python -m veilgate`: never import from the folder Claude works in
        args = ["-P", *args]
    return {
        "type": "command",
        "command": program,
        "args": [*args, *GUARD],
        "timeout": 60,
        "onFailure": "block",
    }


def _is_guard(hook) -> bool:
    return isinstance(hook, dict) and list(hook.get("args") or [])[-2:] == GUARD


def drop_guard(data: dict) -> None:
    """Take our hook out, everyone else's left as they are."""
    hooks = data.get("hooks", {})
    groups = hooks.get("UserPromptSubmit", []) if isinstance(hooks, dict) else None
    if not isinstance(groups, list) or not all(
        isinstance(g, dict) and isinstance(g.get("hooks", []), list) for g in groups
    ):
        raise ValueError("hooks is not in the expected form")
    kept = []
    for group in groups:
        others = [h for h in group.get("hooks", []) if not _is_guard(h)]
        if len(others) == len(group.get("hooks", [])):
            kept.append(group)
        elif others:
            kept.append({**group, "hooks": others})
    if kept:
        hooks["UserPromptSubmit"] = kept
    elif groups:
        hooks.pop("UserPromptSubmit")
        if not hooks:
            data.pop("hooks")


def guard_declared() -> bool:
    try:
        data = read_json(claude_code_settings())
        groups = data.get("hooks", {}).get("UserPromptSubmit", [])
        return data.get("disableAllHooks") is not True and any(
            _is_guard(h) and h.get("onFailure") == "block" for g in groups for h in g["hooks"]
        )
    except (ValueError, OSError, AttributeError, KeyError, TypeError):
        return False


def claude_code(plan: Plan, dry_run: bool, remove: bool = False) -> None:
    path, target = claude_code_settings(), mod_target()
    data = read_json(path)
    env = data.setdefault("env", {})
    if not isinstance(env, dict):
        raise ValueError("env is not an object")
    dirs = [d for d in env.get("CLAUDE_CODE_PLUGIN_DIRS", "").split(os.pathsep) if d]
    before = json.dumps(data.get("hooks"))
    drop_guard(data)
    if remove:
        guarded = json.dumps(data.get("hooks")) != before
        if str(target) not in dirs and not target.exists() and not guarded:
            return
        plan.say(f"Remove the Claude Code add-on ({target}) and its entry in {path}")
        if dry_run:
            return
        shutil.rmtree(target, ignore_errors=True)
        shutil.rmtree(user_config_dir() / "alive", ignore_errors=True)
        command_file().unlink(missing_ok=True)
        dirs = [d for d in dirs if d != str(target)]
        if dirs:
            env["CLAUDE_CODE_PLUGIN_DIRS"] = os.pathsep.join(dirs)
        else:
            env.pop("CLAUDE_CODE_PLUGIN_DIRS", None)
        if not env:
            data.pop("env")
    else:
        source = mod_source()
        if source is None:
            plan.say("Skip the Claude Code add-on: not shipped with this copy of veilgate")
            return
        plan.say(f"Install the Claude Code add-on in {target} and declare it in {path}")
        if dry_run:
            return
        for name in MOD_FILES:  # the add-on itself; its tests stay behind
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / name, target / name)
        command_file().write_text(json.dumps({"command": command()}), encoding="utf-8")
        if str(target) not in dirs:
            env["CLAUDE_CODE_PLUGIN_DIRS"] = os.pathsep.join([*dirs, str(target)])
        hooks = data.setdefault("hooks", {})
        hooks.setdefault("UserPromptSubmit", []).append({"hooks": [guard_entry()]})
        plan.say("Block prompts in Claude Code whenever the add-on is not running")
    backup = path.with_name(path.name + BACKUP_SUFFIX)
    if path.exists() and not backup.exists():
        shutil.copy2(path, backup)
        plan.say(f"Backed up the previous Claude Code settings to {backup}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# --- dictionary template ----------------------------------------------------------------------


def dictionary(plan: Plan, dry_run: bool) -> None:
    folder = user_config_dir()
    if any((folder / n).exists() for n in ("dictionnaire.xlsx", "dictionnaire.csv")):
        return
    target = folder / "dictionnaire-modele.xlsx"
    plan.say(f"Put a dictionary template in {target} (rename it dictionnaire.xlsx to use it)")
    if dry_run:
        return
    folder.mkdir(parents=True, exist_ok=True)
    template = resources.files("veilgate").joinpath("data/dictionnaire-modele.xlsx")
    target.write_bytes(template.read_bytes())


def journal(plan: Plan, dry_run: bool) -> None:
    from .journal import Journal, journal_dir

    plan.say(f"Delete the label journal in {journal_dir()} and its key in the keystore")
    if not dry_run:
        Journal().forget_all()


def token(plan: Plan, dry_run: bool) -> None:
    from .settings import ensure_token, token_path

    if token_path().exists():
        return
    plan.say(f"Create the session API's secret in {token_path()} (readable by you only)")
    if not dry_run:
        ensure_token()


def main(
    roots: list[str],
    remove: bool,
    dry_run: bool,
    no_autostart: bool,
    no_desktop: bool,
    no_claude_code: bool = False,
):
    plan = Plan()
    print("veilgate setup" + (" (dry run, nothing changes)" if dry_run else "") + ":")
    if not no_autostart:
        autostart(plan, dry_run, remove)
    for wanted, path, step in (
        (
            not no_desktop,
            claude_desktop_config(),
            lambda: claude_desktop(plan, roots, dry_run, remove),
        ),
        (not no_claude_code, claude_code_settings(), lambda: claude_code(plan, dry_run, remove)),
    ):
        if not wanted:
            continue
        try:
            step()
        except ValueError as exc:  # damaged by hand: never replaced, and the rest goes on
            plan.failed = True
            plan.say(f"{path} was left as it is: it cannot be read ({exc}). Fix it, then run "
                     "`veilgate setup` again")  # fmt: skip
    if not remove:
        dictionary(plan, dry_run)
        token(plan, dry_run)
    else:
        journal(plan, dry_run)
    if not plan.steps:
        print("- Nothing to do.")
    if not dry_run and not remove and ((not no_desktop and roots) or not no_claude_code):
        print("Restart Claude Code and the Claude desktop app so that they pick up veilgate.")
    return plan

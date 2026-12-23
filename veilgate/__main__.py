"""Command line.

    veilgate                      run the local server (proxy + session API + demo)
    veilgate mask   < in > out    mask stdin within a session, print the result
    veilgate unmask < in > out    restore tokens from that session
    veilgate clip mask            mask the clipboard in place (paste it into any chat)
    veilgate clip unmask          restore the clipboard in place (copy the answer first)
    veilgate mcp --root DIR       file tools for Claude Cowork, over MCP on stdio
    veilgate file mask FILE       write a masked text copy next to a text, Word or Excel file
    veilgate file unmask FILE     write a copy of an answer with the real values back
    veilgate start | stop         start the server in the background, or stop it
    veilgate doctor               check the installation and say what to fix
    veilgate tray                 the icon near the clock, with its shortcuts (Windows)
    veilgate hook prompt|tool     settings hooks for Cowork (block typed personal data)
    veilgate setup --root DIR     per-user setup: start at login, wire Claude Desktop

mask, unmask and clip talk to the running server, which keeps the session's token table
in memory, so the same person gets the same token across messages. They start it if it is
not running.
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from . import local

LOG_BYTES, LOG_FILES = 5_000_000, 3


def log_to(file: str, level: int) -> None:
    """Log to `file` in the user's veilgate folder, and to the console when there is one."""
    import logging.handlers

    from .settings import user_config_dir

    handlers: list[logging.Handler] = []
    if sys.stderr is not None:  # the windowless Windows build has no console
        handlers.append(logging.StreamHandler())
    folder = user_config_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.RotatingFileHandler(
                folder / file, maxBytes=LOG_BYTES, backupCount=LOG_FILES, encoding="utf-8"
            )
        )
    except OSError:
        pass  # a read-only home (the container): console only
    logging.basicConfig(level=level, format="%(asctime)s %(name)s %(message)s", handlers=handlers)


def serve(loaded) -> None:
    import uvicorn

    log_to("veilgate.log", logging.INFO)
    # The icon asks every five seconds: that would bury the rest of the log.
    logging.getLogger("uvicorn.access").addFilter(lambda r: "/healthz" not in r.getMessage())
    uvicorn.run(
        "veilgate.app:create_app",
        factory=True,
        host=loaded["host"],
        port=loaded["port"],
        log_config=None,  # keep the handlers above, file included
        # Without a limit, one connection reset on Windows can keep a stopped server alive.
        timeout_graceful_shutdown=5,
    )


def stop_server(url: str) -> bool:
    """Ask the running server to exit. False when there was none."""
    from .settings import read_token

    token = read_token()
    req = urllib.request.Request(
        f"{url}/veil/stop", data=b"{}", headers={"x-veilgate-token": token or ""}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=10):
            return True
    except urllib.error.HTTPError as exc:
        raise local.ServerError(f"the server refused to stop (HTTP {exc.code})") from exc
    except OSError:
        return False


def stop(url: str) -> None:
    """`veilgate stop`: installers run it before replacing files. The icon goes first, since
    it would start the server again."""
    if sys.platform == "win32":
        from . import tray

        tray.close()
    try:
        print("veilgate: stopping" if stop_server(url) else "veilgate: not running")
    except local.ServerError as exc:
        sys.exit(f"veilgate: {exc}")


def call(url: str, route: str, session: str, texts: list[str]) -> dict:
    try:
        return local.call(url, route, session, texts)
    except local.ServerError as exc:
        sys.exit(f"veilgate: {exc}")


OSA_NOTIFY = 'display notification (system attribute "VEILGATE_MESSAGE") with title "veilgate"'


def clipboard_commands(
    platform: str | None = None, wayland: bool | None = None, which=None
) -> tuple[list[str], list[str]]:
    """(read command, write command) for this desktop."""
    platform = platform or sys.platform
    wayland = bool(os.environ.get("WAYLAND_DISPLAY")) if wayland is None else wayland
    which = which or shutil.which
    if platform == "darwin":
        return ["pbpaste"], ["pbcopy"]
    if wayland and which("wl-paste"):
        return ["wl-paste", "--no-newline"], ["wl-copy"]
    if which("xclip"):
        return ["xclip", "-selection", "clipboard", "-o"], ["xclip", "-selection", "clipboard"]
    sys.exit("veilgate: no clipboard tool found (wl-clipboard or xclip).")


def run_quiet(cmd: list[str], text: str | None = None, env: dict | None = None) -> str:
    return subprocess.run(
        cmd, input=text, capture_output=True, encoding="utf-8", check=True, env=env
    ).stdout


def read_clipboard() -> str:
    return run_quiet(clipboard_commands()[0])


def write_clipboard(text: str) -> None:
    run_quiet(clipboard_commands()[1], text)


def notify_command(platform: str | None = None, which=None) -> list[str] | None:
    platform, which = platform or sys.platform, which or shutil.which
    if platform == "darwin":
        return ["osascript", "-e", OSA_NOTIFY]
    if which("notify-send"):
        return ["notify-send", "-a", "veilgate", "-t", "2500", "veilgate", "$VEILGATE_MESSAGE"]
    return None


def notify(message: str) -> None:
    if sys.platform == "win32":
        from . import tray

        tray.notify(message)
        return
    cmd = notify_command()
    if cmd is None:
        return
    cmd = [message if part == "$VEILGATE_MESSAGE" else part for part in cmd]
    # A missing notification never fails the copy.
    with contextlib.suppress(OSError, subprocess.CalledProcessError):
        run_quiet(cmd, env={**os.environ, "VEILGATE_MESSAGE": message})


def transform(args: argparse.Namespace, action: str, text: str) -> tuple[str, dict]:
    data = call(args.url, f"/veil/{action}", args.session, [text])
    return data["texts"][0], data


def read_stdin() -> str:
    """Piped text, whatever its encoding: Windows would read UTF-8 as its own code page,
    garble the accents and miss the names."""
    if sys.stdin.isatty():
        return sys.stdin.read()
    from . import files

    try:
        return files.decode(sys.stdin.buffer.read()).text
    except files.Unreadable as exc:
        sys.exit(f"veilgate: {exc}")


def write_stdout(text: str) -> None:
    if sys.stdout.isatty():
        sys.stdout.write(text)
    else:
        sys.stdout.buffer.write(text.encode("utf-8"))


def clip(args: argparse.Namespace) -> None:
    """Started from a keyboard shortcut there is no terminal: say what happened in a
    notification, and leave the clipboard as it was on any failure."""
    if sys.platform == "win32":
        from . import tray
        from .files import Unreadable

        action = tray.mask_clipboard if args.action == "mask" else tray.restore_clipboard
        try:
            tray.notify(action(args.url, args.session, tray.words()))
        except (local.ServerError, Unreadable, OSError) as exc:
            tray.notify(str(exc))
            raise SystemExit(1) from exc
        return
    try:
        out, data = transform(args, args.action, read_clipboard())
        write_clipboard(out)
    except SystemExit as exc:
        notify(str(exc.code))
        raise
    except (OSError, subprocess.CalledProcessError) as exc:
        notify(f"veilgate could not use the clipboard ({exc.__class__.__name__}).")
        raise SystemExit(1) from exc
    if args.action == "mask":
        notify(f"{data.get('masked', 0)} value(s) in this session. Paste it into the chat.")
    else:
        notify("Answer restored. Paste it where you need it.")


def file_command(args: argparse.Namespace) -> None:
    from .files import Unreadable

    say = {
        "file_masked": "{n} value(s) masked: {name}",
        "file_restored": "Real values are back: {name}",
    }
    if sys.platform == "win32":
        from .tray import words

        say = words()
    failed, messages = False, []
    for name in args.path:
        try:
            if args.action == "mask":
                target, text = local.mask_file(args.url, args.session, Path(name))
                message = say["file_masked"].format(n=local.labels(text), name=target.name)
            else:
                target, text = local.unmask_file(args.url, args.session, Path(name))
                message = say["file_restored"].format(name=target.name)
        except (Unreadable, local.ServerError) as exc:
            failed, message = True, str(exc)
        except OSError as exc:
            failed, message = True, f"The file could not be written ({exc.__class__.__name__})."
        messages.append(message)
        print(f"veilgate: {message}")
    if sys.stdout is None or not sys.stdout.isatty():  # started from Explorer
        notify("\n".join(messages))
    if failed:
        raise SystemExit(1)


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # a console code page lacks most characters
    try:
        run()
    except SystemExit as exc:
        if sys.stderr is None and isinstance(exc.code, str):
            log_exit(exc.code)
        raise


def log_exit(message: str) -> None:
    """The windowless Windows build has nowhere to print why it stopped: use the log."""
    import datetime

    from .settings import user_config_dir

    with contextlib.suppress(OSError):
        user_config_dir().mkdir(parents=True, exist_ok=True)
        with (user_config_dir() / "veilgate.log").open("a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} stopped: {message}\n")


def run() -> None:
    parser = argparse.ArgumentParser(prog="veilgate", description=__doc__.splitlines()[0])
    parser.add_argument("--host", help="listen address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, help="listen port (default 8787)")
    client = argparse.ArgumentParser(add_help=False)
    client.add_argument("--url", help="the veilgate server (default http://127.0.0.1:8787)")
    client.add_argument(
        "--session", help="session name; use one per conversation to keep token tables apart"
    )
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("serve", help="run the server (default)")
    sub.add_parser("stop", help="stop the running server", parents=[client])
    sub.add_parser("start", help="start the server in the background", parents=[client])
    sub.add_parser("doctor", help="check the installation and say what to fix")
    if sys.platform == "win32":
        sub.add_parser("tray", help="the icon near the clock, with its keyboard shortcuts")
    file = sub.add_parser("file", help="mask or restore a file, as a copy", parents=[client])
    file.add_argument("action", choices=["mask", "unmask"])
    file.add_argument("path", nargs="+")
    sub.add_parser("mask", help="mask stdin", parents=[client])
    sub.add_parser("unmask", help="restore stdin", parents=[client])
    clip_parser = sub.add_parser("clip", help="mask or restore the clipboard", parents=[client])
    mcp = sub.add_parser("mcp", help="run the MCP file tools (Claude Cowork) on stdio")
    mcp.add_argument("--root", action="append", default=[], help="allowed folder (repeat)")
    setup = sub.add_parser("setup", help="per-user setup: start at login, wire Claude Desktop")
    setup.add_argument("--root", action="append", default=[], help="folder Cowork may use")
    setup.add_argument("--remove", action="store_true", help="undo the setup")
    setup.add_argument("--dry-run", action="store_true", help="show what would change")
    setup.add_argument("--no-autostart", action="store_true")
    setup.add_argument("--no-claude-desktop", action="store_true")
    setup.add_argument("--no-claude-code", action="store_true", help="skip the Claude Code add-on")
    config = sub.add_parser("config", help="show or change settings")
    config_sub = config.add_subparsers(dest="config_cmd", required=True)
    config_sub.add_parser("explain", help="every effective value and where it comes from")
    config_set = config_sub.add_parser("set", help="write a value to your settings.toml")
    config_set.add_argument("key")
    config_set.add_argument("value")
    hook = sub.add_parser("hook", help="settings hook for Claude Code / Cowork (stdin JSON)")
    hook.add_argument("event", choices=["prompt", "tool", "addon"])
    clip_parser.add_argument("action", choices=["mask", "unmask"])
    args = parser.parse_args()

    from .settings import SettingsError, explain, load, set_user_value

    flags = {k: getattr(args, k, None) for k in ("host", "port", "url", "session")}
    try:
        loaded = load(flags)
        if args.cmd == "config" and args.config_cmd == "set":
            path = set_user_value(args.key, args.value)
            print(f"{args.key} written to {path}")
            return
    except SettingsError as exc:
        if args.cmd == "doctor":  # its first line says so
            print(local.doctor_report()[0])
        sys.exit(f"veilgate: {exc}")
    for name in loaded.ignored:
        print(f"veilgate: --{name} ignored, locked by the administrator's policy", file=sys.stderr)
    args.url, args.session = loaded["url"], loaded["session"]

    if args.cmd == "config":
        print(explain(loaded))
    elif args.cmd == "stop":
        stop(args.url)
    elif args.cmd == "start":
        report = local.start(args.url)
        if report is None:
            sys.exit("veilgate: the server did not start. Run: veilgate doctor")
        print(f"veilgate: running at {args.url} ({report['status']})")
    elif args.cmd == "doctor":
        text, good = local.doctor_report()
        print(text)
        raise SystemExit(0 if good else 1)
    elif args.cmd == "tray":
        from .tray import main as tray_main

        tray_main()
    elif args.cmd in (None, "serve"):
        serve(loaded)
    elif args.cmd == "setup":
        from .setup import main as setup_main

        plan = setup_main(
            args.root,
            args.remove,
            args.dry_run,
            args.no_autostart,
            args.no_claude_desktop,
            args.no_claude_code,
        )
        if plan.failed:
            raise SystemExit(1)
    elif args.cmd == "hook":
        from .hooks import main as hook_main

        hook_main(args.event)
    elif args.cmd == "mcp":
        from .mcp_server import main as mcp_main

        mcp_main(args.root)
    elif args.cmd in ("mask", "unmask"):
        out, _ = transform(args, args.cmd, read_stdin())
        write_stdout(out)
    elif args.cmd == "file":
        file_command(args)
    else:
        clip(args)


if __name__ == "__main__":
    main()

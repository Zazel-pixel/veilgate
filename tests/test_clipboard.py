"""The clipboard tool on each system, with the helper programs replaced by a fake."""

import subprocess
import sys

import pytest

from veilgate import __main__ as cli


def test_commands_per_system():
    assert cli.clipboard_commands("darwin") == (["pbpaste"], ["pbcopy"])
    found = {"wl-paste": "/usr/bin/wl-paste", "xclip": "/usr/bin/xclip"}.get
    assert cli.clipboard_commands("linux", wayland=True, which=found)[1] == ["wl-copy"]
    assert cli.clipboard_commands("linux", wayland=False, which=found)[0][0] == "xclip"
    with pytest.raises(SystemExit, match="no clipboard tool"):
        cli.clipboard_commands("linux", wayland=False, which=lambda name: None)


def test_notification_text_never_enters_a_script():
    assert "VEILGATE_MESSAGE" in cli.notify_command("darwin")[-1]  # read from the environment


class FakeRun:
    """Stands in for subprocess.run: a clipboard in memory, a list of notifications."""

    def __init__(self, clipboard: str):
        self.clipboard = clipboard
        self.notes: list[str] = []

    def __call__(self, cmd, input=None, env=None, **kwargs):
        if cmd[0] in ("pbpaste", "wl-paste", "xclip") and input is None:
            out = self.clipboard
        elif input is not None:
            self.clipboard, out = input, ""
        else:
            self.notes.append(env["VEILGATE_MESSAGE"])
            out = ""
        return subprocess.CompletedProcess(cmd, 0, stdout=out)


def test_clip_mask_and_unmask_round_trip(monkeypatch):
    fake = FakeRun("Écris à Paul Girard.")
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "run", fake)
    table = {}

    def server(url, route, session, texts):
        if route.endswith("mask") and not route.endswith("unmask"):
            table["<PERSON_1>"] = "Paul Girard"
            return {"texts": [t.replace("Paul Girard", "<PERSON_1>") for t in texts], "masked": 1}
        return {"texts": [t.replace("<PERSON_1>", table["<PERSON_1>"]) for t in texts]}

    monkeypatch.setattr(cli, "call", server)
    monkeypatch.setattr(sys, "argv", ["veilgate", "clip", "mask"])
    cli.main()
    assert fake.clipboard == "Écris à <PERSON_1>."
    fake.clipboard = "Bonjour <PERSON_1>,"
    monkeypatch.setattr(sys, "argv", ["veilgate", "clip", "unmask"])
    cli.main()
    assert fake.clipboard == "Bonjour Paul Girard,"
    assert len(fake.notes) == 2


def test_a_failure_is_notified_and_leaves_the_clipboard_alone(monkeypatch):
    fake = FakeRun("Écris à Paul Girard.")
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "run", fake)

    def no_server(*args):
        raise SystemExit("veilgate: no server at http://127.0.0.1:8787")

    monkeypatch.setattr(cli, "call", no_server)
    monkeypatch.setattr(sys, "argv", ["veilgate", "clip", "mask"])
    with pytest.raises(SystemExit):
        cli.main()
    assert fake.clipboard == "Écris à Paul Girard."
    assert "no server" in fake.notes[0]

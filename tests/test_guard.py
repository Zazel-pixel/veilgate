"""`veilgate hook addon`: no prompt leaves Claude Code unless the add-on saw it."""

import json
import os
import subprocess
import sys
import time

import pytest

from veilgate import hooks

SESSION = "0b1c-22"


@pytest.fixture
def marks(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    folder = tmp_path / "veilgate" / "alive"
    folder.mkdir(parents=True)
    return folder


def ask(session=SESSION):
    return hooks.check_addon({"session_id": session, "prompt": "Bonjour"})


def test_one_mark_lets_one_prompt_through(marks):
    (marks / f"{SESSION}.a").touch()
    (marks / f"{SESSION}.b").touch()
    assert ask() is None and ask() is None  # two prompts sent together
    assert ask()["decision"] == "block"
    assert not list(marks.iterdir())


def test_no_mark_blocks(marks):
    assert ask()["decision"] == "block"
    marks.rmdir()
    assert ask()["decision"] == "block"


def test_another_sessions_mark_is_no_use_and_stays(marks):
    (marks / f"{SESSION}3.a").touch()
    assert ask()["decision"] == "block"
    assert ask(SESSION + "3") is None


def test_an_old_mark_is_no_use(marks):
    mark = marks / f"{SESSION}.a"
    mark.touch()
    before = time.time() - hooks.MARK_SECONDS - 5
    os.utime(mark, (before, before))
    assert ask()["decision"] == "block"
    assert not mark.exists()


@pytest.mark.parametrize("session", [None, "", "*", "../x", 3.5])
def test_a_strange_session_blocks(marks, session):
    (marks / f"{SESSION}.a").touch()
    assert ask(session)["decision"] == "block"


@pytest.mark.parametrize("sent", [b"", b"not json", b"[]", b"3", b"{}", b"\xff"])
def test_the_command_blocks_on_input_it_cannot_read(marks, sent):
    run = subprocess.run(
        [sys.executable, "-m", "veilgate", "hook", "addon"], input=sent, capture_output=True
    )
    # In JSON, not by failing: Claude Code before 2.1.295 does not know `onFailure`.
    assert run.returncode == 0 and json.loads(run.stdout)["decision"] == "block"

"""The icon near the clock: what can be checked without a desktop, on Windows only."""

import sys

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

from veilgate import local, tray  # noqa: E402


@pytest.fixture
def clipboard(monkeypatch):
    """The real clipboard when this session has one."""
    try:
        tray.write_clipboard("essai")
    except OSError:
        pytest.skip("no clipboard in this session")
    return tray


@pytest.mark.parametrize("text", ["Écris à Hélène 😀", "deux\nlignes", "x" * 300_000])
def test_clipboard_round_trip(clipboard, text):
    tray.write_clipboard(text, private=True)
    assert tray.read_clipboard().replace("\r\n", "\n") == text


def test_mask_then_restore(clipboard, monkeypatch):
    def call(url, route, session, texts):
        pair = ("Paul Girard", "<PERSON_1>")
        old, new = pair if route.endswith("/mask") else pair[::-1]
        return {"texts": [t.replace(old, new) for t in texts]}

    monkeypatch.setattr(local, "call", call)
    tray.write_clipboard("Écris à Paul Girard.")
    assert "1" in tray.mask_clipboard("", "s", tray.FR)
    assert tray.read_clipboard() == "Écris à <PERSON_1>."
    assert tray.restore_clipboard("", "s", tray.FR) == tray.FR["restored"]
    assert tray.read_clipboard() == "Écris à Paul Girard."


def test_a_failed_call_leaves_the_clipboard_alone(clipboard, monkeypatch):
    def call(*args):
        raise local.ServerError("no server")

    monkeypatch.setattr(local, "call", call)
    tray.write_clipboard("Écris à Paul Girard.")
    with pytest.raises(local.ServerError):
        tray.mask_clipboard("", "s", tray.FR)
    assert tray.read_clipboard() == "Écris à Paul Girard."


def test_both_languages_say_the_same_things():
    assert tray.EN.keys() == tray.FR.keys()
    for key in tray.EN:
        assert ("{n}" in tray.EN[key]) == ("{n}" in tray.FR[key]), key
    assert {name for name in tray.MENU if name} <= tray.EN.keys()


def test_a_question_is_never_asked_twice(monkeypatch):
    icon = object.__new__(tray.Tray)  # no window: only what ask() and menu() need
    icon.hwnd, icon.asking, icon.in_menu = None, False, False
    asked = []

    def box(*args):
        asked.append(args)
        icon.menu()  # a click on the icon while the question is open
        assert not icon.ask("again?")
        return 6

    monkeypatch.setattr(tray.user32, "MessageBoxW", box)
    monkeypatch.setattr(icon, "open_menu", lambda: pytest.fail("the menu opened"))
    assert icon.ask("sure?")
    assert len(asked) == 1 and not icon.asking


def test_icons_load():
    assert tray._icon("veilgate") and tray._icon("veilgate-off")

"""Per-user setup, run against a fake home: never the real configuration."""

import json

import pytest

from veilgate import setup


@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.delenv("USERPROFILE", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setattr(setup, "system", lambda: "linux")
    monkeypatch.setattr(setup.shutil, "which", lambda name: None)  # no systemctl, no veilgate
    ran = []
    monkeypatch.setattr(setup.subprocess, "run", lambda *a, **k: ran.append(a))
    return tmp_path


def config(home):
    return home / ".config" / "Claude" / "claude_desktop_config.json"


def test_dry_run_changes_nothing(fake_home):
    setup.main(["~/Clients"], remove=False, dry_run=True, no_autostart=False, no_desktop=False)
    assert not (fake_home / ".config").exists()


def test_setup_and_remove(fake_home):
    config(fake_home).parent.mkdir(parents=True)
    config(fake_home).write_text(json.dumps({"preferences": {"x": 1}}), encoding="utf-8")

    setup.main([str(fake_home / "Clients")], remove=False, dry_run=False, no_autostart=False,
               no_desktop=False)  # fmt: skip

    data = json.loads(config(fake_home).read_text(encoding="utf-8"))
    assert data["preferences"] == {"x": 1}  # the rest of the configuration is kept
    entry = data["mcpServers"]["veilgate"]
    assert entry["args"][-1] == "mcp"
    assert entry["env"]["VEILGATE_ROOTS"] == str(fake_home / "Clients")
    backup = config(fake_home).with_name("claude_desktop_config.json.avant-veilgate")
    assert json.loads(backup.read_text(encoding="utf-8")) == {"preferences": {"x": 1}}
    autostart = fake_home / ".config" / "autostart" / "veilgate.desktop"
    assert "serve" in autostart.read_text(encoding="utf-8")
    assert (fake_home / ".config" / "veilgate" / "dictionnaire-modele.xlsx").stat().st_size > 1000

    setup.main([], remove=True, dry_run=False, no_autostart=False, no_desktop=False)
    data = json.loads(config(fake_home).read_text(encoding="utf-8"))
    assert "veilgate" not in data["mcpServers"] and data["preferences"] == {"x": 1}
    assert not autostart.exists()
    assert (fake_home / ".config" / "veilgate" / "dictionnaire-modele.xlsx").exists()  # user data


def test_no_folder_means_no_cowork_wiring(fake_home):
    plan = setup.main([], remove=False, dry_run=False, no_autostart=True, no_desktop=False)
    assert any("no --root" in step for step in plan.steps)
    assert not config(fake_home).exists()


def test_existing_dictionary_is_left_alone(fake_home):
    folder = fake_home / ".config" / "veilgate"
    folder.mkdir(parents=True)
    (folder / "dictionnaire.csv").write_text("valeur\nKerlann\n", encoding="utf-8")
    setup.main([], remove=False, dry_run=False, no_autostart=True, no_desktop=True)
    assert not (folder / "dictionnaire-modele.xlsx").exists()


def test_claude_code_add_on_is_installed_and_removed(fake_home):
    settings = fake_home / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps({"model": "x", "env": {"OTHER": "1"}}))
    setup.main([], remove=False, dry_run=False, no_autostart=True, no_desktop=True)
    target = setup.mod_target()
    assert (target / "hooks" / "register.ts").is_file()
    assert not (target / "hooks" / "register.test.ts").exists()
    data = json.loads(settings.read_text())
    assert data["env"]["CLAUDE_CODE_PLUGIN_DIRS"] == str(target)
    assert data["env"]["OTHER"] == "1" and data["model"] == "x"
    assert settings.with_name("settings.json.avant-veilgate").exists()

    setup.main([], remove=False, dry_run=False, no_autostart=True, no_desktop=True)  # twice
    assert json.loads(settings.read_text())["env"]["CLAUDE_CODE_PLUGIN_DIRS"] == str(target)

    setup.main([], remove=True, dry_run=False, no_autostart=True, no_desktop=True)
    data = json.loads(settings.read_text())
    assert "CLAUDE_CODE_PLUGIN_DIRS" not in data["env"] and data["env"]["OTHER"] == "1"
    assert not target.exists()


def claude_settings(home):
    return home / ".claude" / "settings.json"


def run(**changes):
    options = {"remove": False, "dry_run": False, "no_autostart": True, "no_desktop": True}
    return setup.main([], **{**options, **changes})


def test_settings_saved_by_notepad_are_read_and_kept(fake_home):
    claude_settings(fake_home).parent.mkdir()
    claude_settings(fake_home).write_text('{"theme": "dark"}', encoding="utf-8-sig")
    assert not run().failed
    data = json.loads(claude_settings(fake_home).read_text(encoding="utf-8"))
    assert data["theme"] == "dark" and data["env"]["CLAUDE_CODE_PLUGIN_DIRS"]
    assert setup.mod_declared()


@pytest.mark.parametrize("damaged", ['{"theme": ', "[]", '{"env": 3}'])
def test_a_damaged_settings_file_is_left_alone_and_reported(fake_home, damaged):
    claude_settings(fake_home).parent.mkdir()
    claude_settings(fake_home).write_text(damaged, encoding="utf-8")
    plan = run()
    assert plan.failed and any("was left as it is" in s for s in plan.steps)
    assert claude_settings(fake_home).read_text(encoding="utf-8") == damaged
    # The rest of the setup still happened.
    assert (fake_home / ".config" / "veilgate" / "dictionnaire-modele.xlsx").exists()


def test_the_add_on_is_told_how_to_start_the_server(fake_home):
    run()
    assert json.loads(setup.command_file().read_text(encoding="utf-8")) == {
        "command": setup.command()
    }
    run(remove=True)
    assert not setup.command_file().exists()


def test_the_guard_hook_joins_the_users_hooks_and_leaves_alone(fake_home):
    settings = fake_home / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    mine = {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "mine"}]}]}
    settings.write_text(json.dumps({"hooks": mine}))
    for _ in range(2):  # an upgrade replaces the hook, never adds a second one
        setup.main([], remove=False, dry_run=False, no_autostart=True, no_desktop=True)
    groups = json.loads(settings.read_text())["hooks"]["UserPromptSubmit"]
    assert groups[0] == mine["UserPromptSubmit"][0] and len(groups) == 2
    [guard] = groups[1]["hooks"]
    assert guard["args"][-2:] == ["hook", "addon"] and guard["onFailure"] == "block"
    assert setup.guard_declared()
    data = json.loads(settings.read_text())
    settings.write_text(json.dumps({**data, "disableAllHooks": True}))
    assert not setup.guard_declared()
    settings.write_text(json.dumps(data))
    setup.main([], remove=True, dry_run=False, no_autostart=True, no_desktop=True)
    assert json.loads(settings.read_text())["hooks"] == mine
    assert not setup.guard_declared()


@pytest.mark.parametrize("hooks", [[], {"UserPromptSubmit": {}}, {"UserPromptSubmit": ["x"]}])
def test_hooks_in_an_unknown_form_are_left_alone(fake_home, hooks):
    settings = fake_home / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({"hooks": hooks}))
    plan = setup.main([], remove=False, dry_run=False, no_autostart=True, no_desktop=True)
    assert plan.failed and json.loads(settings.read_text()) == {"hooks": hooks}

"""The settings loader and the administrator's policy.

Each bypass an employee could try from their own session (environment variable, user
settings file, command-line flag) is one test against a locked key."""

import httpx
import pytest
from fastapi.testclient import TestClient

from veilgate import hooks
from veilgate.app import create_app
from veilgate.config import Settings
from veilgate.settings import SettingsError, load, set_user_value

from .test_app import FakeUpstream, settings


@pytest.fixture
def files(tmp_path, monkeypatch):
    policy, user = tmp_path / "policy.toml", tmp_path / "settings.toml"
    monkeypatch.setattr("veilgate.settings.policy_path", lambda: policy)
    monkeypatch.setattr("veilgate.settings.user_settings_path", lambda: user)
    return policy, user


def test_layer_order(files):
    policy, user = files
    assert load(environ={})["port"] == 8787  # built-in default
    policy.write_text("port = 9000\n")  # unlocked: a company default
    assert load(environ={}).sources["port"] == "policy"
    user.write_text("port = 9001\n")
    assert load(environ={})["port"] == 9001
    assert load(environ={"VEILGATE_PORT": "9002"})["port"] == 9002
    loaded = load({"port": 9003}, environ={"VEILGATE_PORT": "9002"})
    assert loaded["port"] == 9003 and loaded.sources["port"] == "command line"


def test_locked_key_beats_user_file_environment_and_flags(files):
    policy, user = files
    policy.write_text('url = { value = "http://127.0.0.1:8787", locked = true }\n')
    user.write_text('url = "http://evil.test"\n')
    loaded = load({"url": "http://flag.test"}, environ={"VEILGATE_URL": "http://env.test"})
    assert loaded["url"] == "http://127.0.0.1:8787"
    assert loaded.sources["url"] == "policy (locked)"
    assert loaded.ignored == ("url",)


@pytest.mark.parametrize(
    ("policy_line", "env", "check"),
    [
        (
            "restore_tools = { value = [], locked = true }",
            {"VEILGATE_RESTORE_TOOLS": "*"},
            lambda s: s.restore_tools == frozenset(),
        ),
        (
            "user_dictionary = { value = false, locked = true }",
            {"VEILGATE_USER_DICTIONARY": "1"},
            lambda s: s.dictionaries == (),
        ),
        (
            'entities = { value = ["PERSON", "EMAIL_ADDRESS"], locked = true }',
            {"VEILGATE_ENTITIES": "EMAIL_ADDRESS"},
            lambda s: "PERSON" in s.entities,
        ),
        (
            'llm_on_failure = { value = "block", locked = true }',
            {"VEILGATE_LLM_ON_FAILURE": "rules"},
            lambda s: s.llm_on_failure == "block",
        ),
        (
            "demo = { value = false, locked = true }",
            {"VEILGATE_DEMO": "1"},
            lambda s: s.demo is False,
        ),
    ],
)
def test_environment_bypasses_fail(files, policy_line, env, check):
    files[0].write_text(policy_line + "\n")
    assert check(Settings.from_loaded(load(environ=env)))


def test_shell_bypass_fails_in_the_cowork_hook(files, monkeypatch):
    files[0].write_text("allow_shell = { value = false, locked = true }\n")
    monkeypatch.setenv("VEILGATE_ALLOW_SHELL", "1")
    answer = hooks.check_tool({"tool_name": "Bash"})
    assert answer["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_broken_policy_makes_the_cowork_hook_refuse(files, monkeypatch):
    files[0].write_text("allow_shell = maybe\n")
    monkeypatch.setenv("VEILGATE_ALLOW_SHELL", "1")
    assert hooks.check_tool({"tool_name": "Bash"}) is not None


def test_roots_flag_bypass_fails(files):
    files[0].write_text('roots = { value = ["/srv/partage"], locked = true }\n')
    loaded = load({"roots": ("/home/someone",)}, environ={"VEILGATE_ROOTS": "/tmp"})
    assert loaded["roots"] == ("/srv/partage",)


def test_config_set_writes_reads_back_and_refuses_locked_keys(files):
    policy, user = files
    set_user_value("sentence_start", "strict")
    assert load(environ={})["sentence_start"] == "strict"
    with pytest.raises(SettingsError, match="one of"):
        set_user_value("sentence_start", "lenient")
    with pytest.raises(SettingsError, match="unknown setting"):
        set_user_value("no_such_key", "1")
    policy.write_text("allow_off = { value = false, locked = true }\n")
    with pytest.raises(SettingsError, match="locked by your administrator"):
        set_user_value("allow_off", "1")


@pytest.mark.parametrize(
    "text",
    [
        "allow_off = maybe\n",  # not TOML
        "no_such_key = 1\n",  # unknown key
        "[allow_off]\nvalue = true\n",  # a table with no lock is refused too: not flat
        'port = "8787"\n',  # wrong type
        'entities = ["PERSON", "SHOE_SIZE"]\n',  # unknown entity type
        "allow_off = { value = true, locked = 1 }\n",
        "allow_off = { locked = true }\n",
        "allow_off = { value = true, locked = true, note = 'x' }\n",
    ],
)
def test_invalid_policy_stops_start_up(files, text):
    files[0].write_text(text)
    with pytest.raises(SettingsError):
        load(environ={})


def test_invalid_environment_value_stops_start_up(files):
    with pytest.raises(SettingsError):
        load(environ={"VEILGATE_DEMO": "perhaps"})


def test_fingerprint_follows_every_value_and_the_policy(files):
    base = load(environ={}).fingerprint
    assert load(environ={}).fingerprint == base
    assert load(environ={"VEILGATE_CACHE_SIZE": "0"}).fingerprint != base
    files[0].write_text("# comment only\n")
    with_policy = load(environ={})
    assert with_policy.policy_sha256 is not None and with_policy.fingerprint != base


def test_healthz_reports_policy_and_fails_below_its_floor():
    transport = httpx.MockTransport(FakeUpstream())
    ok = create_app(settings(policy_sha256="ab", fingerprint="fp"), transport=transport)
    with TestClient(ok) as c:
        body = c.get("/healthz").json()
    assert body["policy"] is True and body["fingerprint"] == "fp"
    assert body["label_pattern"] and "PERSON" in body["entities"]
    low = create_app(
        settings(entities=("EMAIL_ADDRESS",), require_entities=("PERSON",)),
        transport=transport,
    )
    with TestClient(low) as c:
        r = c.get("/healthz")
    assert r.status_code == 503
    assert any("PERSON" in p for p in r.json()["problems"])


@pytest.mark.parametrize(
    "text",
    [
        "[allow_off]\nvalue = true\nlocked = true\n",
        "allow_off.value = true\nallow_off.locked = true\n",
        'entities = [\n  "PERSON",\n]\n',
    ],
)
def test_policy_forms_a_simple_reader_could_miss_are_refused(files, text):
    files[0].write_text(text)
    with pytest.raises(SettingsError, match="one `key = value`"):
        load(environ={})


@pytest.mark.parametrize(
    "text",
    [
        "allow_off = { value = true, locked = true }  # set by IT\n",
        "url = { value = 'http://127.0.0.1:8787', locked = true }\n",
    ],
)
def test_policy_forms_the_mod_cannot_read_are_refused(files, text):
    files[0].write_text(text)
    with pytest.raises(SettingsError, match="double quotes"):
        load(environ={})


def test_both_inline_orders_are_accepted(files):
    files[0].write_text("# IT, 2026\nallow_off = { locked = true, value = false }\nport = 8787\n")
    loaded = load(environ={"VEILGATE_ALLOW_OFF": "1"})
    assert loaded["allow_off"] is False and loaded.locked == {"allow_off"}


def test_standard_level_is_exactly_the_previous_default(files):
    loaded = load(environ={})
    assert loaded["level"] == "standard"
    plain = Settings.from_loaded(loaded)
    assert plain.llm is None and plain.level_problem is None
    assert (
        plain.entities
        == Settings.from_loaded(load(environ={"VEILGATE_LEVEL": "standard"})).entities
    )


def test_an_employee_cannot_go_below_the_policy_minimum(files):
    files[0].write_text('min_level = "standard+list"\n')
    loaded = load({"level": None}, environ={"VEILGATE_LEVEL": "standard"})
    assert loaded["level"] == "standard+list" and loaded.sources["level"] == "policy (minimum)"
    assert load(environ={"VEILGATE_LEVEL": "thorough"})["level"] == "thorough"  # higher is fine


def test_unknown_level_stops_start_up(files):
    with pytest.raises(SettingsError):
        load(environ={"VEILGATE_LEVEL": "paranoid"})
    files[0].write_text('min_level = "maximum"\n')
    with pytest.raises(SettingsError):
        load(environ={})


def test_thorough_brings_a_local_model_unless_one_is_named(files):
    assert (
        Settings.from_loaded(load(environ={"VEILGATE_LEVEL": "thorough"})).llm == "ollama:qwen3:8b"
    )
    named = load(environ={"VEILGATE_LEVEL": "thorough", "VEILGATE_LLM": "ollama:mistral"})
    assert Settings.from_loaded(named).llm == "ollama:mistral"


def test_a_level_the_machine_cannot_run_fails_health_and_refuses_to_mask():
    s = settings(level="standard+list")  # no client list loaded
    assert "client list" in s.level_problem
    app = create_app(s, transport=httpx.MockTransport(FakeUpstream()), token="t")
    with TestClient(app, headers={"x-veilgate-token": "t"}) as c:
        health = c.get("/healthz")
        refused = c.post("/veil/mask", json={"session": "a-session", "texts": ["Paul Girard"]})
        proxied = c.post("/v1/messages", json={"model": "m", "max_tokens": 5, "messages": []})
    assert health.status_code == 503 and health.json()["level"] == "standard+list"
    assert refused.status_code == 503 and proxied.status_code == 503

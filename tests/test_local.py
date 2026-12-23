"""Starting the server, the doctor's report and file copies, without a real server."""

import io
import json
import sys
import types

import pytest

from veilgate import __main__ as cli
from veilgate import hooks, local, setup
from veilgate.session import Session


@pytest.fixture
def server(detector, monkeypatch):
    """`local.call` answered by a session in this process."""
    session = Session(detector)

    def call(url, route, name, texts):
        work = session.mask if route.endswith("/mask") else session.unmask
        return {"texts": [work(t) for t in texts]}

    monkeypatch.setattr(local, "call", call)
    return session


def test_a_file_is_masked_as_a_copy_and_restored_as_another(server, tmp_path):
    source = tmp_path / "contrat Hélène Dupuis.txt"
    source.write_text("Cliente : Hélène Dupuis.\n", encoding="utf-8")
    masked, _ = local.mask_file("", "s", source)
    assert "Dupuis" not in masked.name and masked.name.endswith("(masked).txt")
    assert "Dupuis" not in masked.read_text(encoding="utf-8")
    restored, _ = local.unmask_file("", "s", masked)
    assert "Hélène Dupuis" in restored.read_text(encoding="utf-8-sig")
    assert source.read_text(encoding="utf-8") == "Cliente : Hélène Dupuis.\n"
    again, _ = local.mask_file("", "s", source)
    assert again != masked  # nothing is overwritten


def test_start_leaves_a_running_server_alone(monkeypatch):
    monkeypatch.setattr(local, "health", lambda url, timeout=5: {"status": "ok"})
    monkeypatch.setattr(local, "spawn", lambda args: pytest.fail("started a second server"))
    assert local.start("http://127.0.0.1:8787") == {"status": "ok"}


def test_start_never_starts_anything_for_a_remote_server(monkeypatch):
    monkeypatch.setattr(local, "health", lambda url, timeout=5: None)
    monkeypatch.setattr(local, "spawn", lambda args: pytest.fail("started a local server"))
    assert local.start("http://veilgate.example:8787") is None


def test_start_gives_up_when_the_server_stops_at_once(monkeypatch):
    monkeypatch.setattr(local, "health", lambda url, timeout=5: None)
    monkeypatch.setattr(local, "spawn", lambda args: types.SimpleNamespace(poll=lambda: 1))
    monkeypatch.setattr(local.time, "sleep", lambda s: None)
    assert local.start("http://127.0.0.1:8787") is None


def test_doctor_names_a_stopped_server_and_a_missing_token(monkeypatch, tmp_path):
    monkeypatch.setattr(local, "health", lambda url, timeout=5: None)
    monkeypatch.setattr(setup, "home", lambda: tmp_path)
    monkeypatch.setattr(setup, "autostart_entry", lambda: None)
    text, good = local.doctor_report()
    assert not good
    assert "veilgate start" in text and "No token" in text


def test_the_hook_reads_utf8_whatever_the_code_page(monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(hooks, "check_prompt", lambda p: seen.append(p) or {"reason": "é"})
    raw = json.dumps({"prompt": "Hélène €"}, ensure_ascii=False).encode()
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw), encoding="cp1252"))
    hooks.main("prompt")
    assert seen == [{"prompt": "Hélène €"}]
    out = capsys.readouterr().out
    assert out.isascii() and json.loads(out) == {"reason": "é"}


def test_the_reason_of_a_stop_is_logged_without_a_console(monkeypatch, tmp_path):
    monkeypatch.setattr("veilgate.settings.user_config_dir", lambda: tmp_path)
    monkeypatch.setattr(cli, "run", lambda: sys.exit("veilgate: bad settings"))
    monkeypatch.setattr(sys, "stderr", None)
    with pytest.raises(SystemExit):
        cli.main()
    assert "bad settings" in (tmp_path / "veilgate.log").read_text(encoding="utf-8")


def test_the_server_exits_even_if_a_connection_never_counts_as_closed(monkeypatch):
    """On Windows a reset connection can skip asyncio's bookkeeping: `Server.wait_closed`
    then never returns, and `veilgate stop` left the process running."""
    import asyncio

    import uvicorn

    from veilgate import __main__ as cli

    given = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: given.update(options))
    monkeypatch.setattr(cli, "log_to", lambda *a: None)
    cli.serve({"host": "127.0.0.1", "port": 0})

    async def never(self):
        await asyncio.Event().wait()

    monkeypatch.setattr(asyncio.base_events.Server, "wait_closed", never)

    async def app(scope, receive, send):
        raise RuntimeError("no lifespan, no request")

    given.pop("factory")
    server = uvicorn.Server(uvicorn.Config(app, lifespan="off", **given))

    async def run():
        serving = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.01)
        server.should_exit = True
        await asyncio.wait_for(serving, 10)

    asyncio.run(run())

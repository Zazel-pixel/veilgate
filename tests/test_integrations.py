"""Session mode (Python and HTTP) and the optional local-model detector."""

import json
import os
import stat

import httpx
import pytest
from fastapi.testclient import TestClient

from veilgate import Veil
from veilgate.app import create_app
from veilgate.llm import LlmRecognizer, _plausible
from veilgate.session import Session, SessionStore
from veilgate.settings import ensure_token, read_token, token_path

from .test_app import FakeUpstream, settings

JSON = {"content-type": "application/json"}


def auth() -> dict:
    """The header a client reads from the user's token file (in a temporary folder here)."""
    return {"x-veilgate-token": ensure_token()}


def test_session_keeps_tokens_across_calls(detector):
    veil = Session(detector)
    first = veil.mask("Écris à Paul Girard (paul.girard@exemple.fr).")
    second = veil.mask("Relance PAUL GIRARD demain, puis Camille Roux.")
    assert first == "Écris à <PERSON_1> (<EMAIL_1>)."
    assert second == "Relance <PERSON_1> demain, puis <PERSON_2>."
    assert veil.unmask("Bonjour <PERSON_2>") == "Bonjour Camille Roux"


def test_veil_factory():
    veil = Veil()
    assert veil.mask("Appelle Paul Girard.") == "Appelle <PERSON_1>."


def test_session_store_expires_and_bounds(detector):
    store = SessionStore(detector, ttl=0, max_sessions=2)
    a = store.get("session-a")
    assert store.get("session-a") is not a  # ttl 0: already expired
    store = SessionStore(detector, max_sessions=2)
    store.get("session-1")
    store.get("session-2")
    store.get("session-3")
    assert store.get("session-1", create=False) is None


def test_http_session_api():
    app = create_app(settings(), transport=httpx.MockTransport(FakeUpstream()))
    with TestClient(app, headers=auth()) as c:
        r = c.post(
            "/veil/mask",
            json={"session": "test-session", "texts": ["Écris à Paul Girard."]},
        )
        assert r.status_code == 200
        assert r.json()["texts"] == ["Écris à <PERSON_1>."]
        assert r.json()["masked"] == 1
        assert "tokens" not in r.json()  # values never leave in a response
        r = c.post("/veil/unmask", json={"session": "test-session", "texts": ["<PERSON_1> !"]})
        assert r.json()["texts"] == ["Paul Girard !"]
        assert c.delete("/veil/session/test-session").json() == {"dropped": True}
        r = c.post("/veil/unmask", json={"session": "test-session", "texts": ["<PERSON_1>"]})
        assert r.json()["texts"] == ["<PERSON_1>"]  # forgotten


@pytest.mark.parametrize(
    "payload",
    [{"session": "short", "texts": ["x"]}, {"session": "long-enough", "texts": "x"}, ["x"]],
)
def test_http_session_api_validates(payload):
    app = create_app(settings(), transport=httpx.MockTransport(FakeUpstream()))
    with TestClient(app, headers=auth()) as c:
        assert c.post("/veil/mask", json=payload).status_code == 400


def test_http_session_api_refuses_other_origins():
    app = create_app(settings(), transport=httpx.MockTransport(FakeUpstream()))
    with TestClient(app, headers=auth()) as c:
        r = c.post(
            "/veil/unmask",
            json={"session": "test-session", "texts": ["<PERSON_1>"]},
            headers={**JSON, "origin": "https://evil.example"},
        )
    assert r.status_code == 403


# --- the local-model detector ---------------------------------------------------------


class FakeOllama(httpx.BaseTransport):
    def __init__(self, answer: dict):
        self.answer = answer
        self.prompts: list[str] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.prompts.append(body["messages"][0]["content"])
        return httpx.Response(200, json={"message": {"content": json.dumps(self.answer)}})


def recognizer(answer: dict) -> tuple[LlmRecognizer, FakeOllama]:
    rec = LlmRecognizer("ollama:test-model")
    fake = FakeOllama(answer)
    rec.client = httpx.Client(base_url="http://ollama.test", transport=fake)
    return rec, fake


def test_llm_spans_must_occur_in_the_text():
    rec, _ = recognizer({"people": ["élodie pascal", "Invented Name"], "addresses": []})
    text = "écris à élodie pascal demain"
    found = rec.analyze(text, ["PERSON", "FR_ADDRESS"])
    assert [text[r.start : r.end] for r in found] == ["élodie pascal"]


def test_llm_answers_are_trimmed_to_plausible_shapes():
    assert _plausible("Inès Belkacem called about the invoice", "people") == "Inès Belkacem"
    assert _plausible("Lyon", "addresses") is None
    assert _plausible("12 rue des Lilas", "addresses") == "12 rue des Lilas"
    assert _plausible("x@y.fr", "people") is None


def test_llm_down_falls_back_to_rules_when_allowed():
    rec = LlmRecognizer("ollama:test-model", on_failure="rules")
    rec.client = httpx.Client(
        base_url="http://ollama.test",
        transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("x"))),
    )
    assert rec.analyze("écris à élodie pascal", ["PERSON"]) == []
    assert rec.failures == 1


def test_llm_spec_is_validated():
    with pytest.raises(ValueError):
        LlmRecognizer("openai:gpt")


def test_lost_session_is_refused_not_renumbered():
    app = create_app(settings(), transport=httpx.MockTransport(FakeUpstream()))
    with TestClient(app, headers=auth()) as c:
        first = c.post("/veil/mask", json={"session": "conv-0001", "texts": ["Paul Girard"]})
        gen = first.json()["generation"]
        c.delete("/veil/session/conv-0001")  # expiry, eviction or restart look the same
        again = c.post(
            "/veil/mask",
            json={"session": "conv-0001", "texts": ["Marie Lefèvre"], "generation": gen},
        )
        assert again.status_code == 409
        assert again.json()["error"]["type"] == "session_lost"
        restore = c.post(
            "/veil/unmask",
            json={"session": "conv-0001", "texts": ["<PERSON_1>"], "generation": gen},
        )
        assert restore.status_code == 409


def test_strict_unmask_refuses_unknown_labels():
    app = create_app(settings(), transport=httpx.MockTransport(FakeUpstream()))
    with TestClient(app, headers=auth()) as c:
        gen = c.post(
            "/veil/mask", json={"session": "conv-0002", "texts": ["Écris à Paul Girard."]}
        ).json()["generation"]
        ok = c.post(
            "/veil/unmask",
            json={
                "session": "conv-0002",
                "texts": ["<PERSON_1>"],
                "generation": gen,
                "strict": True,
            },
        )
        assert ok.json()["texts"] == ["Paul Girard"]
        bad = c.post(
            "/veil/unmask",
            json={
                "session": "conv-0002",
                "texts": ["<PERSON_9>"],
                "generation": gen,
                "strict": True,
            },
        )
        assert bad.status_code == 409
        assert bad.json()["error"]["type"] == "unknown_labels"


def test_healthz_runs_a_real_detection():
    app = create_app(settings(), transport=httpx.MockTransport(FakeUpstream()))
    with TestClient(app, headers=auth()) as c:
        r = c.get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok" and r.json()["problems"] == []


def test_healthz_reports_a_broken_detector(detector, monkeypatch):
    monkeypatch.setattr(detector, "_detect_chunk", lambda text: [])
    assert detector.health()["status"] == "degraded"


def test_local_model_failure_blocks_by_default():
    from veilgate.llm import LlmUnavailable

    rec = LlmRecognizer("ollama:test-model")
    rec.client = httpx.Client(
        base_url="http://ollama.test",
        transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("x"))),
    )
    with pytest.raises(LlmUnavailable):
        rec.analyze("écris à élodie pascal", ["PERSON"])


def test_local_model_failure_is_not_cached(monkeypatch):
    from veilgate.detect import Detector
    from veilgate.llm import LlmUnavailable

    det = Detector(llm="ollama:test-model")
    rec = next(r for r in det.analyzer.registry.recognizers if r.name == "LLM")
    rec.client = httpx.Client(
        base_url="http://ollama.test",
        transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("x"))),
    )
    with pytest.raises(LlmUnavailable):
        det.detect("écris à élodie pascal")
    assert det._cache == {}


@pytest.mark.parametrize("headers", [{}, {"x-veilgate-token": "guess"}, {"x-veilgate-token": ""}])
def test_session_api_refuses_calls_without_the_token(headers):
    app = create_app(settings(), transport=httpx.MockTransport(FakeUpstream()))
    with TestClient(app) as c:
        for method, path in [
            ("POST", "/veil/mask"),
            ("POST", "/veil/unmask"),
            ("DELETE", "/veil/session/test-session"),
        ]:
            body = {"session": "test-session", "texts": ["Paul Girard"]}
            r = c.request(method, path, json=body, headers=headers)
            assert r.status_code == 401, path
        assert c.get("/healthz").status_code == 200  # health needs no token


def test_token_file_is_private_and_kept():
    first = ensure_token()
    assert len(first) == 64 and read_token() == first
    assert ensure_token() == first  # running clients keep working
    if os.name == "posix":
        assert stat.S_IMODE(token_path().stat().st_mode) == 0o600


def test_prompt_hook_checks_in_process_without_a_token():
    from veilgate import hooks

    assert read_token() is None
    assert hooks._entities_via_server("Écris à Paul Girard.") is None


def test_stop_needs_the_token_and_signals_the_server(monkeypatch):
    import signal
    import threading

    started = []
    monkeypatch.setattr(
        threading,
        "Timer",
        lambda delay, fn, args: (
            started.append((fn, args)) or type("T", (), {"start": lambda self: None})()
        ),
    )
    app = create_app(settings(), transport=httpx.MockTransport(FakeUpstream()))
    with TestClient(app) as c:
        assert c.post("/veil/stop").status_code == 401
        assert started == []
        assert c.post("/veil/stop", headers=auth()).json() == {"stopping": True}
    assert started == [(signal.raise_signal, (signal.SIGINT,))]

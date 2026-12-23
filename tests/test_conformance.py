"""The conformance kit: the same checks on every provider adapter, against a fake upstream
that records everything it receives. A surface is called supported only once it passes."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from veilgate.app import create_app

from .providers import PROVIDERS, Provider, Upstream
from .test_app import settings

NAME, EMAIL = "Camille Roux", "camille.roux@exemple.fr"
PROMPT = f"Écris à {NAME} ({EMAIL}) pour la relancer."
TEXT = "Bonjour <PERSON_1>, voici votre mail : <EMAIL_1>."
RESTORED = f"Bonjour {NAME}, voici votre mail : {EMAIL}."
ARGS = {"note": "Rappeler <PERSON_1>"}
ARGS_PIECES = ['{"note": "Rappeler <PER', 'SON_1>"}']

pytestmark = pytest.mark.parametrize("p", PROVIDERS, ids=lambda p: p.name)


def run(p: Provider, reply, body=None, path=None, tools=frozenset({"save_note"}), headers=None):
    upstream = Upstream(reply)
    app = create_app(settings(restore_tools=tools), transport=httpx.MockTransport(upstream))
    with TestClient(app) as c:
        r = c.post(
            path or p.path,
            json=body if body is not None else p.request(PROMPT, False),
            headers={**p.auth, "cookie": "session=secret", **(headers or {})},
        )
    return r, upstream


def test_nothing_real_reaches_the_provider(p):
    r, up = run(p, lambda req: httpx.Response(200, json=p.answer(TEXT, [])))
    assert r.status_code == 200
    seen = up.seen()
    assert NAME not in seen and EMAIL not in seen
    assert "<PERSON_1>" in seen
    sent = up.requests[0].headers
    assert all(sent.get(k) == v for k, v in p.auth.items())  # the provider's own auth passes
    assert "cookie" not in sent  # nothing else does


def test_plain_answer_and_allowed_tool_call_are_restored(p):
    answer = p.answer(TEXT, [("save_note", ARGS), ("send_mail", {"to": "<EMAIL_1>"})])
    r, _ = run(p, lambda req: httpx.Response(200, json=answer))
    assert p.text_of(r.json()) == RESTORED
    args = dict(p.args_of(r.json()))
    assert json.loads(args["save_note"]) == {"note": f"Rappeler {NAME}"}
    assert "<EMAIL_1>" in args["send_mail"]  # a tool not allowed keeps its labels


def test_streamed_answer_and_allowed_tool_call_are_restored(p):
    pieces = ["Bonjour <PER", "SON_1>, voici votre mail : <EM", "AIL_1>."]
    calls = [("save_note", ARGS_PIECES), ("send_mail", ['{"to": "<EMAIL_1>"}'])]
    body = p.stream(pieces, calls)
    r, _ = run(
        p,
        lambda req: httpx.Response(
            200, content=body, headers={"content-type": "text/event-stream"}
        ),
        body=p.request(PROMPT, True),
        path=p.stream_path,
    )
    assert r.status_code == 200
    assert p.stream_text(r.content) == RESTORED
    args = dict(p.stream_args(r.content))
    assert json.loads(args["save_note"]) == {"note": f"Rappeler {NAME}"}
    assert "<EMAIL_1>" in args["send_mail"]


def test_by_default_no_tool_gets_real_values(p):
    r, _ = run(
        p,
        lambda req: httpx.Response(200, json=p.answer(TEXT, [("save_note", ARGS)])),
        tools=frozenset(),
    )
    assert "<PERSON_1>" in dict(p.args_of(r.json()))["save_note"]


@pytest.mark.parametrize(
    ("reply", "status"),
    [
        (lambda req: httpx.Response(500, json={"error": {"message": "boom"}}), 500),
        (lambda req: httpx.Response(200, content=b"<html>not json</html>"), 502),
        (lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("slow")), 504),
        (lambda req: (_ for _ in ()).throw(httpx.ConnectError("down")), 502),
    ],
    ids=["server-error", "malformed", "timeout", "unreachable"],
)
def test_failures_are_refused_not_passed_as_success(p, reply, status):
    r, _ = run(p, reply)
    assert r.status_code == status


@pytest.mark.parametrize("change", ["extra_field", "unknown_part", "binary_part"])
def test_what_veilgate_cannot_inspect_is_refused(p, change):
    body = p.request(PROMPT, False)
    if change == "extra_field":
        body.update(p.extra_field)
    else:
        getattr(p, change)(body)
    r, up = run(p, lambda req: httpx.Response(200, json=p.answer(TEXT, [])), body=body)
    assert r.status_code == 422
    assert up.requests == []  # nothing was forwarded

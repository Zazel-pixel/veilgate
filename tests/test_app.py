"""End-to-end through the HTTP proxy, with a fake upstream that records what it receives."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from veilgate.app import create_app
from veilgate.config import Settings
from veilgate.detect import DEFAULT_ENTITIES

from .conftest import SPACY_MODEL

SECRETS = ["Camille Roux", "camille.roux@exemple.fr", "06 12 34 56 78"]
PROMPT = "Écris à Camille Roux (camille.roux@exemple.fr, 06 12 34 56 78) pour la relancer."


def settings(**over) -> Settings:
    base = dict(
        upstream="https://upstream.test",
        spacy_model=SPACY_MODEL,
        entities=DEFAULT_ENTITIES,
        allow_list=(),
        score_threshold=0.5,
        sentence_start="names",
        on_binary="block",
        demo=True,
        demo_model="m",
        timeout=10,
    )
    base.update(over)
    return Settings(**base)


class FakeUpstream:
    def __init__(self, stream: bool = False):
        self.seen: list[dict] = []
        self.headers: list[httpx.Headers] = []
        self.stream = stream

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.seen.append(body)
        self.headers.append(request.headers)
        if request.url.path.endswith("count_tokens"):
            return httpx.Response(200, json={"input_tokens": 12})
        echo = "Bonjour <PERSON_1>, je vous écris à <EMAIL_1>. Tél : <PHONE_1>."
        if not self.stream:
            return httpx.Response(
                200,
                json={"type": "message", "content": [{"type": "text", "text": echo}]},
                headers={"request-id": "req_1"},
            )
        events = [
            ("message_start", {"type": "message_start", "message": {}}),
            (
                "content_block_start",
                {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {"type": "text", "text": ""},
                },
            ),
        ]
        for i in range(0, len(echo), 5):
            events.append(
                (
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": 0,
                        "delta": {"type": "text_delta", "text": echo[i : i + 5]},
                    },
                )
            )
        events += [
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            ("message_stop", {"type": "message_stop"}),
        ]
        sse = "".join(f"event: {n}\ndata: {json.dumps(d)}\n\n" for n, d in events)
        return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})


def client(upstream: FakeUpstream, **over) -> TestClient:
    return TestClient(create_app(settings(**over), transport=httpx.MockTransport(upstream)))


def request_body(stream: bool = False) -> dict:
    return {
        "model": "m",
        "max_tokens": 50,
        "stream": stream,
        "messages": [{"role": "user", "content": PROMPT}],
    }


HEADERS = {"x-api-key": "test-key", "anthropic-version": "2023-06-01", "cookie": "nope"}


def assert_clean(upstream: FakeUpstream) -> None:
    sent = json.dumps(upstream.seen, ensure_ascii=False)
    for s in SECRETS:
        assert s not in sent


def test_non_streaming_roundtrip():
    up = FakeUpstream()
    with client(up) as c:
        r = c.post("/v1/messages", json=request_body(), headers=HEADERS)
    assert r.status_code == 200
    assert_clean(up)
    assert r.json()["content"][0]["text"] == (
        "Bonjour Camille Roux, je vous écris à camille.roux@exemple.fr. Tél : 06 12 34 56 78."
    )
    assert json.loads(r.headers["x-veilgate-masked"]) == {"PERSON": 1, "EMAIL": 1, "PHONE": 1}
    assert r.headers["request-id"] == "req_1"
    assert up.headers[0]["x-api-key"] == "test-key"
    assert "cookie" not in up.headers[0]


def test_streaming_roundtrip():
    up = FakeUpstream(stream=True)
    with client(up) as c:
        r = c.post("/v1/messages", json=request_body(stream=True), headers=HEADERS)
    assert r.status_code == 200
    assert_clean(up)
    text = ""
    for line in r.text.splitlines():
        if line.startswith("data: "):
            d = json.loads(line[6:])
            if d.get("type") == "content_block_delta":
                text += d["delta"]["text"]
    assert text == (
        "Bonjour Camille Roux, je vous écris à camille.roux@exemple.fr. Tél : 06 12 34 56 78."
    )


def test_count_tokens_is_masked():
    up = FakeUpstream()
    with client(up) as c:
        r = c.post("/v1/messages/count_tokens", json=request_body(), headers=HEADERS)
    assert r.status_code == 200
    assert_clean(up)


def test_binary_blocks_blocked_by_default():
    up = FakeUpstream()
    body = request_body()
    body["messages"][0]["content"] = [
        {"type": "text", "text": PROMPT},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AA=="}},
    ]
    with client(up) as c:
        r = c.post("/v1/messages", json=body, headers=HEADERS)
    assert r.status_code == 422
    assert up.seen == []


@pytest.mark.parametrize("path", ["/v1/models", "/v1/messages/batches", "/v1/files"])
def test_unknown_endpoints_fail_closed(path):
    up = FakeUpstream()
    with client(up) as c:
        r = c.post(path, json=request_body(), headers=HEADERS)
    assert r.status_code == 404
    assert up.seen == []


def test_upstream_error_is_passed_through():
    def failing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"type": "error", "error": {"type": "rate_limit_error"}})

    app = create_app(settings(), transport=httpx.MockTransport(failing))
    with TestClient(app) as c:
        r = c.post("/v1/messages", json=request_body(), headers=HEADERS)
    assert r.status_code == 429


@pytest.mark.parametrize(
    "patch",
    [
        {"mcp_servers": [{"type": "url", "url": "https://x.test", "name": "x"}]},
        {"container": "c1"},
        {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "search_result",
                            "source": "s",
                            "title": "Camille Roux",
                            "content": [],
                        }
                    ],
                }
            ]
        },
    ],
)
def test_unknown_fields_and_blocks_fail_closed(patch):
    up = FakeUpstream()
    body = request_body() | patch
    with client(up) as c:
        r = c.post("/v1/messages", json=body, headers=HEADERS)
    assert r.status_code == 422
    assert up.seen == []


def test_metadata_stop_sequences_and_tool_descriptions_are_masked():
    up = FakeUpstream()
    body = request_body() | {
        "metadata": {"user_id": "camille.roux@exemple.fr"},
        "stop_sequences": ["Camille Roux"],
        "tools": [
            {
                "name": "mail",
                "description": "Envoie un mail au 06 12 34 56 78.",
                "input_schema": {"type": "object"},
            }
        ],
    }
    with client(up) as c:
        r = c.post("/v1/messages", json=body, headers=HEADERS)
    assert r.status_code == 200
    assert_clean(up)

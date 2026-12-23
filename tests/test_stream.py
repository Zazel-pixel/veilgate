import json

import pytest

from veilgate.pseudonymize import Mapping, json_escape
from veilgate.stream import Restorer, SSERestorer

NAME = 'Camille "Cam" Roux'


@pytest.fixture
def mapping() -> Mapping:
    m = Mapping()
    m.add(NAME, "PERSON")
    m.add("camille.roux@exemple.fr", "EMAIL_ADDRESS")
    return m


def run(r: Restorer, chunks: list[str]) -> str:
    return "".join(r.feed(c) for c in chunks) + r.flush()


@pytest.mark.parametrize(
    "chunks",
    [
        ["Bonjour <PERSON_1>!"],
        ["Bonjour <", "PERSON_1>!"],
        ["Bonjour <PER", "SON", "_", "1", ">!"],
        ["Bonjour<PER", "SON_1>!"],
    ],
)
def test_split_tokens_are_restored(mapping, chunks):
    assert run(Restorer(mapping), chunks).replace("Bonjour" + NAME, f"Bonjour {NAME}") == (
        f"Bonjour {NAME}!"
    )


@pytest.mark.parametrize(
    "chunks", [["a < b", " et c"], ["Personne ", "ici"], ["x <", "div>"], ["Bonjour <PERSON_9>"]]
)
def test_ordinary_text_passes_unchanged(mapping, chunks):
    assert run(Restorer(mapping), chunks) == "".join(chunks)


def test_json_escape_inside_tool_input(mapping):
    r = Restorer(mapping, json_escape)
    out = run(r, ['{"to": "<PER', 'SON_1>"}'])
    assert json.loads(out) == {"to": NAME}


async def lines(raw: str):
    for line in raw.split("\n"):
        yield line


def sse(*events: tuple[str, dict]) -> str:
    return "".join(f"event: {n}\ndata: {json.dumps(d)}\n\n" for n, d in events)


async def test_sse_rewrite_text_and_tool(mapping):
    raw = sse(
        ("message_start", {"type": "message_start", "message": {}}),
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": "Hi <PERS"},
            },
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": "ON_1"},
            },
        ),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 1,
                "content_block": {"type": "tool_use", "id": "t", "name": "mail", "input": {}},
            },
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 1,
                "delta": {"type": "input_json_delta", "partial_json": '{"to": "<EMA'},
            },
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 1,
                "delta": {
                    "type": "input_json_delta",
                    "partial_json": 'IL_1>", "who": "<PERSON_1>"}',
                },
            },
        ),
        ("content_block_stop", {"type": "content_block_stop", "index": 1}),
        ("message_stop", {"type": "message_stop"}),
    )
    out = b"".join([c async for c in SSERestorer(mapping).rewrite(lines(raw))]).decode()
    text, partial = "", ""
    for line in out.splitlines():
        if line.startswith("data: "):
            d = json.loads(line[6:])
            if d.get("type") == "content_block_delta":
                text += d["delta"].get("text", "")
                partial += d["delta"].get("partial_json", "")
    assert text == f"Hi {NAME}"
    assert json.loads(partial) == {"to": "camille.roux@exemple.fr", "who": NAME}
    assert out.rstrip().endswith('data: {"type": "message_stop"}')


async def test_buffered_text_is_flushed_when_stream_ends_early(mapping):
    raw = sse(
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": "Hi <PERS"},
            },
        ),
    )
    out = b"".join([c async for c in SSERestorer(mapping).rewrite(lines(raw))]).decode()
    text = "".join(
        json.loads(line[6:])["delta"]["text"]
        for line in out.splitlines()
        if line.startswith("data: ") and '"content_block_delta"' in line
    )
    assert text == "Hi <PERS"

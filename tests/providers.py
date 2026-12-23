"""What the conformance kit needs to know about each provider: how a request, a plain
answer and a streamed answer look, and where the text and tool arguments sit in them."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx


def sse(events: list[tuple[str | None, Any]]) -> bytes:
    out = []
    for name, data in events:
        line = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        out.append((f"event: {name}\n" if name else "") + f"data: {line}\n\n")
    return "".join(out).encode()


def data_lines(body: bytes) -> list[Any]:
    out = []
    for line in body.decode().splitlines():
        if line.startswith("data:") and line[5:].strip() != "[DONE]":
            out.append(json.loads(line[5:]))
    return out


@dataclass
class Provider:
    name: str
    path: str
    stream_path: str
    auth: dict[str, str]
    request: Callable[[str, bool], dict]
    """(user text, stream) -> request body, with one tool `save_note` declared."""
    answer: Callable[[str, list[tuple[str, dict]]], dict]
    """(text, [(tool name, args)]) -> a whole answer."""
    stream: Callable[[list[str], list[tuple[str, list[str]]]], bytes]
    """(text pieces, [(tool name, argument JSON pieces)]) -> a streamed answer."""
    text_of: Callable[[dict], str]
    args_of: Callable[[dict], list[tuple[str, str]]]
    """A whole answer -> [(tool name, arguments as JSON text)]."""
    stream_text: Callable[[bytes], str]
    stream_args: Callable[[bytes], list[tuple[str, str]]]
    extra_field: dict
    unknown_part: Callable[[dict], None]
    binary_part: Callable[[dict], None]


# --- Anthropic ------------------------------------------------------------------------


def _a_request(text: str, stream: bool) -> dict:
    return {
        "model": "m",
        "max_tokens": 50,
        "stream": stream,
        "tools": [{"name": "save_note", "input_schema": {"type": "object"}}],
        "messages": [{"role": "user", "content": text}],
    }


def _a_answer(text: str, calls: list) -> dict:
    content = [{"type": "text", "text": text}]
    content += [
        {"type": "tool_use", "id": f"t{i}", "name": n, "input": a} for i, (n, a) in enumerate(calls)
    ]
    return {"type": "message", "role": "assistant", "content": content}


def _a_stream(pieces: list[str], calls: list) -> bytes:
    ev: list = [("message_start", {"type": "message_start", "message": {}})]
    ev.append(
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
        )
    )
    for p in pieces:
        ev.append(
            (
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": p},
                },
            )
        )
    ev.append(("content_block_stop", {"type": "content_block_stop", "index": 0}))
    for i, (name, parts) in enumerate(calls, start=1):
        block = {"type": "tool_use", "id": f"t{i}", "name": name, "input": {}}
        ev.append(
            (
                "content_block_start",
                {"type": "content_block_start", "index": i, "content_block": block},
            )
        )
        for p in parts:
            delta = {"type": "input_json_delta", "partial_json": p}
            ev.append(
                ("content_block_delta", {"type": "content_block_delta", "index": i, "delta": delta})
            )
        ev.append(("content_block_stop", {"type": "content_block_stop", "index": i}))
    ev.append(("message_stop", {"type": "message_stop"}))
    return sse(ev)


def _a_stream_text(body: bytes) -> str:
    return "".join(
        d["delta"].get("text", "")
        for d in data_lines(body)
        if d.get("type") == "content_block_delta" and d["delta"]["type"] == "text_delta"
    )


def _a_stream_args(body: bytes) -> list:
    names, args = {}, {}
    for d in data_lines(body):
        if d.get("type") == "content_block_start" and d["content_block"]["type"] == "tool_use":
            names[d["index"]] = d["content_block"]["name"]
            args[d["index"]] = ""
        if d.get("type") == "content_block_delta" and d["delta"]["type"] == "input_json_delta":
            args[d["index"]] += d["delta"]["partial_json"]
    return [(names[i], args[i]) for i in names]


ANTHROPIC = Provider(
    name="anthropic",
    path="/v1/messages",
    stream_path="/v1/messages",
    auth={"x-api-key": "sk-test", "anthropic-version": "2023-06-01"},
    request=_a_request,
    answer=_a_answer,
    stream=_a_stream,
    text_of=lambda b: "".join(x["text"] for x in b["content"] if x["type"] == "text"),
    args_of=lambda b: [
        (x["name"], json.dumps(x["input"], ensure_ascii=False))
        for x in b["content"]
        if x["type"] == "tool_use"
    ],
    stream_text=_a_stream_text,
    stream_args=_a_stream_args,
    extra_field={"mcp_servers": []},
    unknown_part=lambda b: b["messages"][0].update(content=[{"type": "video", "url": "x"}]),
    binary_part=lambda b: b["messages"][0].update(
        content=[
            {
                "type": "image",
                "source": {"type": "base64", "media_type": "image/png", "data": "AA=="},
            }
        ]
    ),
)


# --- OpenAI ---------------------------------------------------------------------------


def _o_request(text: str, stream: bool) -> dict:
    return {
        "model": "m",
        "stream": stream,
        "tools": [
            {
                "type": "function",
                "function": {"name": "save_note", "parameters": {"type": "object"}},
            }
        ],
        "messages": [{"role": "system", "content": "Be brief."}, {"role": "user", "content": text}],
    }


def _o_answer(text: str, calls: list) -> dict:
    message: dict = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = [
            {"id": f"c{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}
            for i, (n, a) in enumerate(calls)
        ]
    return {
        "id": "x",
        "object": "chat.completion",
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
    }


def _o_stream(pieces: list[str], calls: list) -> bytes:
    ev: list = [(None, {"choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}}]})]
    for p in pieces:
        ev.append((None, {"choices": [{"index": 0, "delta": {"content": p}}]}))
    for t, (name, parts) in enumerate(calls):
        for j, p in enumerate(parts):
            call: dict = {"index": t, "function": {"arguments": p}}
            if j == 0:
                call.update(id=f"c{t}", type="function")
                call["function"]["name"] = name
            ev.append((None, {"choices": [{"index": 0, "delta": {"tool_calls": [call]}}]}))
    ev.append((None, {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}))
    ev.append((None, "[DONE]"))
    return sse(ev)


def _o_stream_text(body: bytes) -> str:
    return "".join(
        c["delta"].get("content") or "" for d in data_lines(body) for c in d.get("choices", [])
    )


def _o_stream_args(body: bytes) -> list:
    names, args = {}, {}
    for d in data_lines(body):
        for c in d.get("choices", []):
            for call in c["delta"].get("tool_calls") or []:
                i = call["index"]
                if "name" in call.get("function", {}):
                    names[i] = call["function"]["name"]
                args[i] = args.get(i, "") + call["function"].get("arguments", "")
    return [(names[i], args[i]) for i in sorted(names)]


OPENAI = Provider(
    name="openai",
    path="/v1/chat/completions",
    stream_path="/v1/chat/completions",
    auth={"authorization": "Bearer sk-test"},
    request=_o_request,
    answer=_o_answer,
    stream=_o_stream,
    text_of=lambda b: b["choices"][0]["message"]["content"],
    args_of=lambda b: [
        (c["function"]["name"], c["function"]["arguments"])
        for c in b["choices"][0]["message"].get("tool_calls") or []
    ],
    stream_text=_o_stream_text,
    stream_args=_o_stream_args,
    extra_field={"audio": {"voice": "alloy"}},
    unknown_part=lambda b: b["messages"][1].update(content=[{"type": "video", "url": "x"}]),
    binary_part=lambda b: b["messages"][1].update(
        content=[{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]
    ),
)


# --- Gemini ---------------------------------------------------------------------------


def _g_request(text: str, stream: bool) -> dict:
    return {
        "systemInstruction": {"parts": [{"text": "Be brief."}]},
        "tools": [{"functionDeclarations": [{"name": "save_note", "description": "Save a note."}]}],
        "contents": [{"role": "user", "parts": [{"text": text}]}],
    }


def _g_answer(text: str, calls: list) -> dict:
    parts: list = [{"text": text}] + [{"functionCall": {"name": n, "args": a}} for n, a in calls]
    return {
        "candidates": [
            {"index": 0, "content": {"role": "model", "parts": parts}, "finishReason": "STOP"}
        ]
    }


def _g_stream(pieces: list[str], calls: list) -> bytes:
    ev: list = []
    for p in pieces:
        ev.append(
            (
                None,
                {
                    "candidates": [
                        {"index": 0, "content": {"role": "model", "parts": [{"text": p}]}}
                    ]
                },
            )
        )
    for name, parts in calls:  # Gemini sends a function call whole, in one event
        call = {"functionCall": {"name": name, "args": json.loads("".join(parts))}}
        ev.append(
            (None, {"candidates": [{"index": 0, "content": {"role": "model", "parts": [call]}}]})
        )
    ev.append(
        (
            None,
            {
                "candidates": [
                    {"index": 0, "content": {"role": "model", "parts": []}, "finishReason": "STOP"}
                ]
            },
        )
    )
    return sse(ev)


def _g_parts(d: dict) -> list:
    return [p for c in d.get("candidates", []) for p in (c.get("content") or {}).get("parts", [])]


GEMINI = Provider(
    name="gemini",
    path="/v1beta/models/gemini-test:generateContent",
    stream_path="/v1beta/models/gemini-test:streamGenerateContent?alt=sse",
    auth={"x-goog-api-key": "g-test"},
    request=_g_request,
    answer=_g_answer,
    stream=_g_stream,
    text_of=lambda b: "".join(p.get("text", "") for p in _g_parts(b)),
    args_of=lambda b: [
        (p["functionCall"]["name"], json.dumps(p["functionCall"]["args"], ensure_ascii=False))
        for p in _g_parts(b)
        if "functionCall" in p
    ],
    stream_text=lambda body: "".join(
        p.get("text", "") for d in data_lines(body) for p in _g_parts(d)
    ),
    stream_args=lambda body: [
        (p["functionCall"]["name"], json.dumps(p["functionCall"]["args"], ensure_ascii=False))
        for d in data_lines(body)
        for p in _g_parts(d)
        if "functionCall" in p
    ],
    extra_field={"cachedContent": "cachedContents/abc"},
    unknown_part=lambda b: b["contents"][0]["parts"].append({"executableCode": {"code": "x"}}),
    binary_part=lambda b: b["contents"][0]["parts"].append(
        {"inlineData": {"mimeType": "image/png", "data": "AA=="}}
    ),
)

PROVIDERS = [ANTHROPIC, OPENAI, GEMINI]


class Upstream:
    """A fake provider: records every request, answers with what the test scripted."""

    def __init__(self, reply: Callable[[httpx.Request], httpx.Response]):
        self.reply = reply
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.reply(request)

    def seen(self) -> str:
        return "\n".join(r.content.decode() + str(r.url) for r in self.requests)

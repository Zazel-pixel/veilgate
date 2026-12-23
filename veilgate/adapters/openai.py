"""The OpenAI chat format (`/v1/chat/completions`), also spoken by many other providers.

Only Chat Completions is proxied. The Responses API (`/v1/responses`) keeps conversation
state on the provider's side, which veilgate cannot inspect: it is refused with 404.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

from ..pseudonymize import Mapping, Slot, ToolPolicy, json_escape, tool_allowed
from ..stream import Restorer

NAME = "openai"
UPSTREAM_SETTING = "upstream_openai"
ROUTES = ("/v1/chat/completions",)
FORWARD_REQUEST_HEADERS = frozenset(
    {"authorization", "openai-organization", "openai-project", "openai-beta"}
)
FORWARD_RESPONSE_PREFIXES = ("x-request-id", "openai-", "retry-after", "x-ratelimit-")

KNOWN_KEYS = frozenset(
    {
        "model",
        "messages",
        "temperature",
        "top_p",
        "n",
        "stream",
        "stream_options",
        "stop",
        "max_tokens",
        "max_completion_tokens",
        "presence_penalty",
        "frequency_penalty",
        "logit_bias",
        "logprobs",
        "top_logprobs",
        "seed",
        "user",
        "tools",
        "tool_choice",
        "parallel_tool_calls",
        "response_format",
        "reasoning_effort",
        "metadata",
        "service_tier",
        "store",
    }
)
"""Anything else (audio, web search options, predicted outputs, new features) is refused
rather than forwarded unread."""

PARAMETER_KEYS = frozenset(
    {
        "model",
        "temperature",
        "top_p",
        "n",
        "stream",
        "stream_options",
        "max_tokens",
        "max_completion_tokens",
        "presence_penalty",
        "frequency_penalty",
        "logit_bias",
        "logprobs",
        "top_logprobs",
        "seed",
        "user",
        "parallel_tool_calls",
        "reasoning_effort",
        "service_tier",
        "store",
    }
)
ROLES = frozenset({"system", "developer", "user", "assistant", "tool"})
TEXT_PARTS = frozenset({"text", "refusal"})
BINARY_PARTS = frozenset({"image_url", "input_audio", "file"})
STRUCTURAL_KEYS = frozenset(
    {
        "type",
        "id",
        "tool_call_id",
        "name",
        "role",
        "detail",
        "format",
        "strict",
        "required",
        "enum",
        "pattern",
        "$ref",
        "$schema",
        "additionalProperties",
    }
)


def unsupported(body: dict[str, Any]) -> str | None:
    extra = sorted(set(body) - KNOWN_KEYS)
    if extra:
        return f"unsupported request fields: {', '.join(extra)}"
    messages = body.get("messages")
    if not isinstance(messages, list) or not all(isinstance(m, dict) for m in messages):
        return "messages must be a list of objects"
    for tool in body.get("tools", []) or []:
        if not isinstance(tool, dict) or tool.get("type", "function") != "function":
            return "only function tools are supported"
    for msg in messages:
        if msg.get("role") not in ROLES:
            return f"unsupported message role: {msg.get('role')!r}"
        if "audio" in msg or "function_call" in msg:
            return "audio and legacy function_call messages are not supported"
        content = msg.get("content")
        if content is None or isinstance(content, str):
            continue
        if not isinstance(content, list):
            return "content must be a string or a list of parts"
        for part in content:
            kind = part.get("type") if isinstance(part, dict) else None
            if kind not in TEXT_PARTS | BINARY_PARTS:
                return f"unsupported content part type: {kind!r}"
    return None


def _walk(value: Any, holder: Any, key: Any) -> Iterator[Slot]:
    if isinstance(value, str):
        yield (holder, key)
    elif isinstance(value, dict):
        if value.get("type") in BINARY_PARTS:
            return
        for k in value:
            if k not in STRUCTURAL_KEYS:
                yield from _walk(value[k], value, k)
    elif isinstance(value, list):
        for i in range(len(value)):
            yield from _walk(value[i], value, i)


def request_slots(body: dict[str, Any]) -> list[Slot]:
    """Every free-text string, in conversation order: tool definitions, then messages.
    Tool call arguments are JSON strings; labels contain no quote, so masking inside them
    keeps the JSON valid."""
    slots: list[Slot] = []
    for k in [*(k for k in body if k != "messages"), "messages"]:
        if k in body and k not in PARAMETER_KEYS:
            slots.extend(_walk(body[k], body, k))
    return slots


def binary_blocks(body: dict[str, Any]) -> int:
    return sum(
        1
        for msg in body.get("messages", [])
        if isinstance(msg, dict) and isinstance(msg.get("content"), list)
        for part in msg["content"]
        if isinstance(part, dict) and part.get("type") in BINARY_PARTS
    )


def call_kind(body: dict[str, Any], path: str, query: dict[str, str]) -> str | None:
    return "stream" if body.get("stream") else "plain"


def upstream_target(path: str, query: dict[str, str]) -> str:
    return path


def _restore_arguments(arguments: Any, mapping: Mapping) -> Any:
    return mapping.restore(arguments, json_escape) if isinstance(arguments, str) else arguments


def restore_response(
    body: dict[str, Any], mapping: Mapping, tools: ToolPolicy = None
) -> dict[str, Any]:
    for choice in body.get("choices", []) or []:
        message = choice.get("message") if isinstance(choice, dict) else None
        if not isinstance(message, dict):
            continue
        for field in ("content", "refusal"):
            if isinstance(message.get(field), str):
                message[field] = mapping.restore(message[field])
        for call in message.get("tool_calls") or []:
            function = call.get("function") if isinstance(call, dict) else None
            if isinstance(function, dict) and tool_allowed(tools, function.get("name")):
                function["arguments"] = _restore_arguments(function.get("arguments"), mapping)
    return body


class StreamRewriter:
    """Rewrites a chat completion stream (`data: {chunk}` lines, then `data: [DONE]`).

    Text and refusals get one buffer per choice; each allowed tool call gets one per
    (choice, tool index), with JSON escaping. A call's name arrives in its first delta,
    so arguments of a call whose name is not allowed keep their labels."""

    def __init__(self, mapping: Mapping, tools: ToolPolicy = None) -> None:
        self.mapping = mapping
        self.tools = tools
        self.text: dict[tuple[int, str], Restorer] = {}
        self.calls: dict[tuple[int, int], Restorer | None] = {}

    @staticmethod
    def _line(data: Any) -> bytes:
        return f"data: {json.dumps(data, ensure_ascii=False)}\n\n".encode()

    def error_event(self, message: str) -> bytes:
        return self._line({"error": {"message": message, "type": "api_error"}})

    def _flush_choice(self, index: int) -> dict[str, Any]:
        """The held-back text of one choice, as a delta."""
        delta: dict[str, Any] = {}
        for (i, field), restorer in list(self.text.items()):
            if i == index and (rest := restorer.flush()):
                delta[field] = rest
        calls = []
        for (i, t), restorer in list(self.calls.items()):
            if i == index and restorer is not None and (rest := restorer.flush()):
                calls.append({"index": t, "function": {"arguments": rest}})
        if calls:
            delta["tool_calls"] = calls
        return delta

    def handle(self, chunk: Any) -> list[bytes]:
        if not isinstance(chunk, dict):
            return [self._line(chunk)]
        for choice in chunk.get("choices", []) or []:
            if not isinstance(choice, dict):
                continue
            index = choice.get("index", 0)
            delta = choice.get("delta")
            if isinstance(delta, dict):
                for field in ("content", "refusal"):
                    if isinstance(delta.get(field), str):
                        restorer = self.text.setdefault((index, field), Restorer(self.mapping))
                        delta[field] = restorer.feed(delta[field])
                for call in delta.get("tool_calls") or []:
                    if not isinstance(call, dict):
                        continue
                    key = (index, call.get("index", 0))
                    function = call.get("function") or {}
                    if key not in self.calls:
                        allowed = tool_allowed(self.tools, function.get("name"))
                        self.calls[key] = Restorer(self.mapping, json_escape) if allowed else None
                    restorer = self.calls[key]
                    if restorer is not None and isinstance(function.get("arguments"), str):
                        function["arguments"] = restorer.feed(function["arguments"])
            if choice.get("finish_reason") and isinstance(delta, dict):
                for field, value in self._flush_choice(index).items():
                    if field == "tool_calls":
                        delta.setdefault("tool_calls", []).extend(value)
                    else:
                        delta[field] = (delta.get(field) or "") + value
        return [self._line(chunk)]

    def _flush_all(self) -> list[bytes]:
        indexes = sorted({i for i, _ in self.text} | {i for i, _ in self.calls})
        out = []
        for index in indexes:
            delta = self._flush_choice(index)
            if delta:
                out.append(self._line({"choices": [{"index": index, "delta": delta}]}))
        return out

    async def rewrite(self, lines: AsyncIterator[str]) -> AsyncIterator[bytes]:
        async for line in lines:
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if raw == "[DONE]":
                for chunk in self._flush_all():
                    yield chunk
                yield b"data: [DONE]\n\n"
                continue
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                yield f"data: {raw}\n\n".encode()
                continue
            for chunk in self.handle(payload):
                yield chunk
        # A stream cut before [DONE] must not swallow held-back text.
        for chunk in self._flush_all():
            yield chunk

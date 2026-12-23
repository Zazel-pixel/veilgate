"""The Gemini API (`models/{model}:generateContent`, `:streamGenerateContent`,
`:countTokens`), under `/v1beta` and `/v1`.

Streaming is proxied only as server-sent events (`?alt=sse`). Without it, Gemini streams
one JSON array, which veilgate does not rewrite: refused with an explanation.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

from ..pseudonymize import Mapping, Slot, ToolPolicy, restore_value, tool_allowed
from ..stream import Restorer

NAME = "gemini"
UPSTREAM_SETTING = "upstream_gemini"
ROUTES = ("/v1beta/models/{target}", "/v1/models/{target}")
FORWARD_REQUEST_HEADERS = frozenset({"x-goog-api-key", "authorization", "x-goog-user-project"})
FORWARD_RESPONSE_PREFIXES = ("x-goog-", "retry-after")
FORWARD_QUERY = ("key", "alt")

KNOWN_KEYS = frozenset(
    {"contents", "systemInstruction", "tools", "toolConfig", "generationConfig", "safetySettings"}
)
"""`cachedContent` (content stored on Google's side, never seen by veilgate) and any new
field are refused."""
PARAMETER_KEYS = frozenset({"toolConfig", "safetySettings"})
TEXT_PART_KEYS = frozenset({"text", "functionCall", "functionResponse"})
BINARY_PART_KEYS = frozenset({"inlineData", "fileData"})
PART_META_KEYS = frozenset({"thought", "thoughtSignature"})
TOOL_KEYS = frozenset({"functionDeclarations"})
STRUCTURAL_KEYS = frozenset(
    {
        "role",
        "name",
        "id",
        "type",
        "mimeType",
        "fileUri",
        "thought",
        "thoughtSignature",
        "format",
        "required",
        "enum",
        "nullable",
        "responseMimeType",
        "$ref",
        "$schema",
    }
)


def unsupported(body: dict[str, Any]) -> str | None:
    extra = sorted(set(body) - KNOWN_KEYS)
    if extra:
        return f"unsupported request fields: {', '.join(extra)}"
    contents = body.get("contents")
    if not isinstance(contents, list) or not all(isinstance(c, dict) for c in contents):
        return "contents must be a list of objects"
    for tool in body.get("tools", []) or []:
        if not isinstance(tool, dict) or set(tool) - TOOL_KEYS:
            # Google Search, code execution and URL context bring in content veilgate
            # never sees on the way in.
            return "only function declarations are supported as tools"
    system = body.get("systemInstruction")
    for content in [*contents, *([system] if isinstance(system, dict) else [])]:
        parts = content.get("parts")
        if not isinstance(parts, list):
            return "parts must be a list"
        for part in parts:
            if not isinstance(part, dict):
                return "a part must be an object"
            kinds = set(part) - PART_META_KEYS
            if len(kinds) != 1 or not kinds <= TEXT_PART_KEYS | BINARY_PART_KEYS:
                return f"unsupported part: {sorted(kinds)}"
    return None


def _walk(value: Any, holder: Any, key: Any) -> Iterator[Slot]:
    if isinstance(value, str):
        yield (holder, key)
    elif isinstance(value, dict):
        for k in value:
            if k not in STRUCTURAL_KEYS and k not in BINARY_PART_KEYS:
                yield from _walk(value[k], value, k)
    elif isinstance(value, list):
        for i in range(len(value)):
            yield from _walk(value[i], value, i)


def request_slots(body: dict[str, Any]) -> list[Slot]:
    slots: list[Slot] = []
    order = ["systemInstruction", *(k for k in body if k not in ("systemInstruction", "contents"))]
    for k in [*order, "contents"]:
        if k in body and k not in PARAMETER_KEYS:
            slots.extend(_walk(body[k], body, k))
    return slots


def binary_blocks(body: dict[str, Any]) -> int:
    system = body.get("systemInstruction")
    contents = [*(body.get("contents") or []), *([system] if isinstance(system, dict) else [])]
    return sum(
        1
        for content in contents
        if isinstance(content, dict)
        for part in content.get("parts") or []
        if isinstance(part, dict) and set(part) & BINARY_PART_KEYS
    )


def call_kind(body: dict[str, Any], path: str, query: dict[str, str]) -> str | None:
    """`plain`, `stream`, `count`, `needs-sse`, or None for a method veilgate refuses."""
    method = path.rpartition(":")[2]
    if method == "generateContent":
        return "plain"
    if method == "streamGenerateContent":
        return "stream" if query.get("alt") == "sse" else "needs-sse"
    if method == "countTokens":
        return "count"
    return None


def upstream_target(path: str, query: dict[str, str]) -> str:
    kept = {k: v for k, v in query.items() if k in FORWARD_QUERY}
    if not kept:
        return path
    from urllib.parse import urlencode

    return f"{path}?{urlencode(kept)}"


def _restore_parts(parts: Any, mapping: Mapping, tools: ToolPolicy) -> None:
    for part in parts or []:
        if not isinstance(part, dict):
            continue
        if isinstance(part.get("text"), str):
            part["text"] = mapping.restore(part["text"])
        call = part.get("functionCall")
        if isinstance(call, dict) and tool_allowed(tools, call.get("name")):
            call["args"] = restore_value(call.get("args"), mapping)


def restore_response(
    body: dict[str, Any], mapping: Mapping, tools: ToolPolicy = None
) -> dict[str, Any]:
    for candidate in body.get("candidates", []) or []:
        if isinstance(candidate, dict) and isinstance(candidate.get("content"), dict):
            _restore_parts(candidate["content"].get("parts"), mapping, tools)
    return body


class StreamRewriter:
    """Rewrites `streamGenerateContent?alt=sse`: each event is a whole response holding
    the next piece of text. Text gets one buffer per candidate; function calls arrive
    whole in one event and are restored there when allowed."""

    def __init__(self, mapping: Mapping, tools: ToolPolicy = None) -> None:
        self.mapping = mapping
        self.tools = tools
        self.text: dict[int, Restorer] = {}

    @staticmethod
    def _line(data: Any) -> bytes:
        return f"data: {json.dumps(data, ensure_ascii=False)}\n\n".encode()

    def error_event(self, message: str) -> bytes:
        return self._line({"error": {"code": 502, "message": message, "status": "UNAVAILABLE"}})

    def handle(self, chunk: Any) -> list[bytes]:
        if not isinstance(chunk, dict):
            return [self._line(chunk)]
        for position, candidate in enumerate(chunk.get("candidates", []) or []):
            if not isinstance(candidate, dict):
                continue
            index = candidate.get("index", position)
            content = candidate.get("content")
            parts = content.get("parts") if isinstance(content, dict) else None
            for part in parts or []:
                if not isinstance(part, dict):
                    continue
                if isinstance(part.get("text"), str):
                    restorer = self.text.setdefault(index, Restorer(self.mapping))
                    part["text"] = restorer.feed(part["text"])
                call = part.get("functionCall")
                if isinstance(call, dict) and tool_allowed(self.tools, call.get("name")):
                    call["args"] = restore_value(call.get("args"), self.mapping)
            if candidate.get("finishReason") and index in self.text:
                rest = self.text.pop(index).flush()
                if rest:
                    if not isinstance(content, dict):
                        content = candidate["content"] = {"role": "model", "parts": []}
                    content.setdefault("parts", []).append({"text": rest})
        return [self._line(chunk)]

    async def rewrite(self, lines: AsyncIterator[str]) -> AsyncIterator[bytes]:
        async for line in lines:
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                yield f"data: {raw}\n\n".encode()
                continue
            for chunk in self.handle(payload):
                yield chunk
        for index, restorer in list(self.text.items()):
            rest = restorer.flush()
            if rest:
                content = {"role": "model", "parts": [{"text": rest}]}
                yield self._line({"candidates": [{"index": index, "content": content}]})
        self.text.clear()

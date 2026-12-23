"""The Anthropic Messages API (`/v1/messages`, `/v1/messages/count_tokens`)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

from ..pseudonymize import Mapping, Slot, ToolPolicy, json_escape, restore_value, tool_allowed
from ..stream import Restorer

NAME = "anthropic"
UPSTREAM_SETTING = "upstream"
ROUTES = ("/v1/messages", "/v1/messages/count_tokens")
FORWARD_REQUEST_HEADERS = frozenset(
    {"x-api-key", "authorization", "anthropic-version", "anthropic-beta"}
)
FORWARD_RESPONSE_PREFIXES = ("request-id", "anthropic-", "retry-after", "x-should-retry")


def call_kind(body: dict[str, Any], path: str, query: dict[str, str]) -> str | None:
    if path.endswith("/count_tokens"):
        return "count"
    return "stream" if body.get("stream") else "plain"


def upstream_target(path: str, query: dict[str, str]) -> str:
    return path


KNOWN_KEYS = frozenset(
    {
        "model",
        "messages",
        "system",
        "max_tokens",
        "stream",
        "temperature",
        "top_p",
        "top_k",
        "stop_sequences",
        "metadata",
        "tools",
        "tool_choice",
        "thinking",
        "service_tier",
    }
)
"""Request fields veilgate knows. Anything else (mcp_servers, container, new API
features) is refused rather than forwarded unread."""

PARAMETER_KEYS = frozenset(
    {"model", "max_tokens", "stream", "temperature", "top_p", "top_k", "thinking", "service_tier"}
)
"""Top-level fields that are settings, not content: never rewritten."""

KNOWN_BLOCKS = frozenset(
    {"text", "tool_use", "tool_result", "thinking", "redacted_thinking", "image", "document"}
)
OPAQUE_BLOCKS = frozenset({"thinking", "redacted_thinking", "image", "document"})
"""Blocks never rewritten: thinking blocks are signed by the API and must round-trip byte
for byte; images and documents are binary (refused by default, see `binary_blocks`)."""

STRUCTURAL_KEYS = frozenset(
    {
        "type",
        "id",
        "tool_use_id",
        "name",
        "role",
        "signature",
        "media_type",
        "data",
        "file_id",
        "cache_control",
        "ttl",
        "required",
        "enum",
        "format",
        "pattern",
        "$ref",
        "$schema",
    }
)
"""Keys whose string values are identifiers or schema syntax, not prose. Every other
string in the request, at any depth, is masked: citations, tool and schema descriptions,
metadata, fields added by future API versions."""


def unsupported(body: dict[str, Any]) -> str | None:
    """Why veilgate cannot safely forward this request, or None."""
    extra = sorted(set(body) - KNOWN_KEYS)
    if extra:
        return f"unsupported request fields: {', '.join(extra)}"
    messages = body.get("messages")
    if not isinstance(messages, list) or not all(isinstance(m, dict) for m in messages):
        return "messages must be a list of objects"
    tools = body.get("tools", [])
    if not isinstance(tools, list):
        return "tools must be a list"
    for tool in tools:
        if not isinstance(tool, dict) or tool.get("type", "custom") != "custom":
            # Server tools (web search, code execution) fetch and return content veilgate
            # never sees on the way in.
            return "only custom tools are supported"

    def check(content: Any) -> str | None:
        if content is None or isinstance(content, str):
            return None
        if not isinstance(content, list):
            return "content must be a string or a list of blocks"
        for block in content:
            kind = block.get("type") if isinstance(block, dict) else None
            if kind not in KNOWN_BLOCKS:
                return f"unsupported content block type: {kind!r}"
            if kind == "tool_result" and (err := check(block.get("content"))):
                return err
        return None

    if err := check(body.get("system")):
        return err
    for msg in messages:
        if err := check(msg.get("content")):
            return err
    return None


def _walk(value: Any, holder: Any, key: Any) -> Iterator[Slot]:
    if isinstance(value, str):
        yield (holder, key)
    elif isinstance(value, dict):
        if value.get("type") in OPAQUE_BLOCKS:
            return
        for k in value:
            if k not in STRUCTURAL_KEYS:
                yield from _walk(value[k], value, k)
    elif isinstance(value, list):
        for i in range(len(value)):
            yield from _walk(value[i], value, i)


def request_slots(body: dict[str, Any]) -> list[Slot]:
    """Every free-text string in the request, in conversation order (system first)."""
    slots: list[Slot] = []
    order = ["system", *(k for k in body if k not in ("system", "messages")), "messages"]
    for k in order:
        if k in body and k not in PARAMETER_KEYS:
            slots.extend(_walk(body[k], body, k))
    return slots


def binary_blocks(body: dict[str, Any]) -> int:
    """Count image/document blocks: veilgate cannot inspect them."""

    def count(content: Any) -> int:
        if not isinstance(content, list):
            return 0
        n = 0
        for block in content:
            if isinstance(block, dict):
                if block.get("type") in ("image", "document"):
                    n += 1
                elif block.get("type") == "tool_result":
                    n += count(block.get("content"))
        return n

    return count(body.get("system")) + sum(
        count(m.get("content")) for m in body.get("messages", []) if isinstance(m, dict)
    )


def restore_response(
    body: dict[str, Any], mapping: Mapping, tools: ToolPolicy = None
) -> dict[str, Any]:
    """Put real values back in text blocks, and in the arguments of tool calls the
    policy allows. A tool argument is a destination the model chooses: restoring it hands
    real values to whatever the tool reaches (see SECURITY.md)."""
    for block in body.get("content", []) or []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            block["text"] = mapping.restore(block.get("text", ""))
        elif block.get("type") == "tool_use" and tool_allowed(tools, block.get("name")):
            block["input"] = restore_value(block.get("input"), mapping)
    return body


class SSERestorer:
    """Rewrites a Messages API event stream, restoring tokens in text and tool input."""

    def __init__(self, mapping: Mapping, tools: ToolPolicy = None) -> None:
        self.mapping = mapping
        self.tools = tools
        self.blocks: dict[int, tuple[str, Restorer]] = {}

    def _event(self, name: str, data: Any) -> bytes:
        return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()

    def error_event(self, message: str) -> bytes:
        return self._event(
            "error", {"type": "error", "error": {"type": "api_error", "message": message}}
        )

    def handle(self, name: str, data: Any) -> list[bytes]:
        if not isinstance(data, dict):
            return [self._event(name, data)]
        kind = data.get("type", name)
        if kind == "content_block_start":
            block = data.get("content_block", {})
            idx = data.get("index", 0)
            if block.get("type") == "text":
                self.blocks[idx] = ("text_delta", Restorer(self.mapping))
                block["text"] = self.mapping.restore(block.get("text", ""))
            elif block.get("type") == "tool_use" and tool_allowed(self.tools, block.get("name")):
                self.blocks[idx] = ("input_json_delta", Restorer(self.mapping, json_escape))
            return [self._event(name, data)]

        if kind == "content_block_delta":
            idx = data.get("index", 0)
            delta = data.get("delta", {})
            entry = self.blocks.get(idx)
            if entry and delta.get("type") == entry[0]:
                field = "text" if entry[0] == "text_delta" else "partial_json"
                out = entry[1].feed(delta.get(field, ""))
                if not out:
                    return []
                delta[field] = out
            return [self._event(name, data)]

        if kind == "content_block_stop":
            idx = data.get("index", 0)
            events = []
            entry = self.blocks.pop(idx, None)
            if entry:
                rest = entry[1].flush()
                if rest:
                    field = "text" if entry[0] == "text_delta" else "partial_json"
                    events.append(
                        self._event(
                            "content_block_delta",
                            {
                                "type": "content_block_delta",
                                "index": idx,
                                "delta": {"type": entry[0], field: rest},
                            },
                        )
                    )
            events.append(self._event(name, data))
            return events

        return [self._event(name, data)]

    async def rewrite(self, lines: AsyncIterator[str]) -> AsyncIterator[bytes]:
        name, data_lines = "message", []
        async for line in lines:
            if line == "":
                if data_lines:
                    raw = "\n".join(data_lines)
                    try:
                        payload = json.loads(raw)
                    except json.JSONDecodeError:
                        yield f"event: {name}\ndata: {raw}\n\n".encode()
                    else:
                        for chunk in self.handle(name, payload):
                            yield chunk
                name, data_lines = "message", []
            elif line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if data_lines:
            raw = "\n".join(data_lines)
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                yield f"event: {name}\ndata: {raw}\n\n".encode()
            else:
                for chunk in self.handle(name, payload):
                    yield chunk
        # A stream cut before content_block_stop must not swallow buffered text.
        for idx in list(self.blocks):
            for chunk in self.handle(
                "content_block_stop", {"type": "content_block_stop", "index": idx}
            )[:-1]:
                yield chunk


StreamRewriter = SSERestorer

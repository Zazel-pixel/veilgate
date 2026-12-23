"""One adapter per provider API. Each module exposes the same names:

- `NAME`, `UPSTREAM_SETTING` (the setting holding its upstream address), `ROUTES`;
- `FORWARD_REQUEST_HEADERS`, `FORWARD_RESPONSE_PREFIXES`: what passes through untouched;
- `unsupported(body)`: why a request cannot be forwarded safely, or None;
- `request_slots(body)`: every free-text string, as (container, key), in order;
- `binary_blocks(body)`: how many images or files the request holds;
- `call_kind(body, path, query)`: `plain`, `stream`, `count`, or None to refuse;
- `upstream_target(path, query)`: the upstream path and the query kept;
- `restore_response(body, mapping, tools)` and `StreamRewriter(mapping, tools)`.

The detection core, the label table, the restorer and the sessions are shared.
"""

from __future__ import annotations

from . import anthropic, gemini, openai

ADAPTERS = (anthropic, openai, gemini)

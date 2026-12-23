# For developers

## Quick start

Requires [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Zazel-pixel/veilgate && cd veilgate
uv sync
uv run veilgate            # http://127.0.0.1:8787, in front of api.anthropic.com
```

Point any Messages API client at it:

```python
import anthropic

client = anthropic.Anthropic(base_url="http://127.0.0.1:8787")  # key from ANTHROPIC_API_KEY
raw = client.messages.with_raw_response.create(
    model="claude-haiku-5-5",
    max_tokens=300,
    messages=[{"role": "user", "content": "Écris à Marie Lefèvre (marie.lefevre@orange.fr)."}],
)
print(raw.headers["x-veilgate-masked"])  # {"PERSON":1,"EMAIL":1}
reply = raw.parse()
print(next(b.text for b in reply.content if b.type == "text"))  # real values
```

The demo page is off by default, since it spends the API key found in the environment.
Start with `VEILGATE_DEMO=1 uv run veilgate` to open it at `http://127.0.0.1:8787/`.

![The demo page: what you type, what the model receives, what you read](demo.jpg)

Checked against the Anthropic API with the official Python SDK (`claude-haiku-5-5`):
plain and streamed text, and tool calls whose arguments carry the masked values, plain
and streamed. Day-to-day development runs against Ollama.

### Free local demo with Ollama

Ollama serves the same Messages API, so no API key or credit is needed:

```bash
VEILGATE_UPSTREAM=http://127.0.0.1:11434 VEILGATE_DEMO=1 VEILGATE_DEMO_MODEL=qwen3:8b uv run veilgate
```

### Docker

```bash
docker compose up -d                # in front of api.anthropic.com
```

With an Ollama container instead (the demo page is off unless enabled):

```bash
VEILGATE_UPSTREAM=http://ollama:11434 VEILGATE_DEMO=1 VEILGATE_DEMO_MODEL=qwen3:8b \
  docker compose --profile local up -d
docker compose exec ollama ollama pull qwen3:8b
```

The container runs as a non-root user with a read-only filesystem and no capabilities, and
is published on loopback only: veilgate has no authentication of its own.

## Development

```bash
uv run pytest                                          # unit and end-to-end tests
uv run ruff check . && uv run ruff format --check .
uv run python eval/generate.py && uv run python eval/run.py   # rebuild the results
```

The end-to-end tests run the proxy against a fake upstream that records every request,
and assert that no real value ever reaches it.

# Configuration

Every setting can be written in three places. A later place wins over an earlier one:

1. **The administrator's policy**, `policy.toml` in a system folder (see below), for the
   keys it sets without locking: a company default the employee may change.
2. **The employee's own file**, `settings.toml` in their veilgate folder
   (`~/.config/veilgate/`, `%APPDATA%\veilgate\` on Windows). `veilgate config set KEY
   VALUE` writes it.
3. **Environment variables**, `VEILGATE_` followed by the key in capitals, then the
   command-line flags (`--port`, `--url`, `--root`).

A key the policy **locks** wins over all three. `veilgate config explain` prints every
effective value and where it came from.

## The administrator's policy

| System | File |
|---|---|
| Windows | `C:\ProgramData\veilgate\policy.toml` |
| macOS | `/Library/Application Support/veilgate/policy.toml` |
| Linux | `/etc/veilgate/policy.toml` |

Create it with admin rights, readable by every user and writable by administrators only.
The location is fixed: no variable moves it.

```toml
# One key per line. Strings in "double quotes", no comment after a value.
dictionary = { value = ["C:\\Partage\\clients.xlsx"], locked = true }
user_dictionary = { value = false, locked = true }
allow_off = { value = false, locked = true }
restore_tools = { value = [], locked = true }
llm_on_failure = { value = "block", locked = true }
require_entities = ["PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "IBAN_CODE", "FR_NIR"]
min_level = "standard+list"
sentence_start = "strict"
```

- `key = { value = ..., locked = true }` imposes the value. The employee's file, the
  environment and command-line flags are ignored for that key. `veilgate config set`
  refuses it and says why.
- `key = value` is only a company default.
- `min_level` is the lowest detection level allowed (`standard`, `standard+list`,
  `thorough`). An employee who chooses a lower one gets the minimum.
- `require_entities` is a floor: `/healthz` reports the server unhealthy (HTTP 503) when
  one of these types is not masked, and the Claude Code add-on then sends nothing.
- veilgate refuses to start on a policy it cannot read: an unknown key, a wrong type, a
  `[section]`, a value over several lines. Better stopped than running without the
  administrator's settings.

The keys are the variables below in lower case, without `VEILGATE_`: `VEILGATE_ALLOW_OFF`
is `allow_off`. Lists are TOML arrays (`["PERSON", "EMAIL_ADDRESS"]`), booleans `true` or
`false`. `/healthz` reports whether a policy is active, the SHA-256 of its file and a
fingerprint of the effective settings. The Claude Code add-on reads the same file and
refuses to send when the server reports a different one, or none.

**Limit:** the policy protects against mistakes and casual changes. An employee with admin
rights on their computer, or one who runs a modified veilgate, can get around it. Device
management (no admin rights, an allow-list of programs) closes that.

## Settings

Environment variables are written `VEILGATE_KEY`. A boolean is `1` or `0`; a list is
comma-separated, a list of folders separated by `:` (`;` on Windows).

| Variable | Default | Meaning |
|---|---|---|
| `VEILGATE_UPSTREAM` | `https://api.anthropic.com` | Where masked Anthropic requests go (`/v1/messages`) |
| `VEILGATE_UPSTREAM_OPENAI` | `https://api.openai.com` | Where masked OpenAI-format requests go (`/v1/chat/completions`); any compatible provider |
| `VEILGATE_UPSTREAM_GEMINI` | `https://generativelanguage.googleapis.com` | Where masked Gemini requests go (`/v1beta/models/...`) |
| `VEILGATE_HOST` / `VEILGATE_PORT` | `127.0.0.1` / `8787` | Listen address |
| `VEILGATE_LEVEL` | `standard` | `standard`, `standard+list` (needs a client list) or `thorough` (adds a local model). See [How it works](HOW-IT-WORKS.md#detection-levels) |
| `VEILGATE_ENTITIES` | all but location and organization | Comma-separated types to mask |
| `VEILGATE_ALLOW` | `Claude,Anthropic,Claude Code,Claude Desktop,Cowork` | Comma-separated values never masked (your product names, public figures). Setting it replaces the default |
| `VEILGATE_SCORE_THRESHOLD` | `0.5` | Minimum detection confidence |
| `VEILGATE_SENTENCE_START` | `names` | `strict`, `names` or `loose` (see above) |
| `VEILGATE_ON_BINARY` | `block` | `block` refuses image and document blocks; `pass` sends them **unmasked** |
| `VEILGATE_SPACY_MODEL` | `fr_core_news_md` | spaCy pipeline |
| `VEILGATE_ALLOWED_ORIGINS` | `127.0.0.1,localhost,::1` | Hosts whose browser pages may call the proxy |
| `VEILGATE_DICTIONARY` | unset | Spreadsheets (.xlsx, .csv, .txt) of terms to mask always; several separated by `:` (`;` on Windows) |
| `VEILGATE_USER_DICTIONARY` | `1` | `0` ignores the user's own `dictionnaire.*` in `~/.config/veilgate/` (`%APPDATA%\veilgate\` on Windows) |
| `VEILGATE_DICTIONARY_CAPITALIZED` | `0` | `1` requires a capital for every listed term whose row does not say otherwise |
| `VEILGATE_LLM` | unset | Add a local model to detection, e.g. `ollama:qwen3:8b` |
| `VEILGATE_LLM_URL` | `http://127.0.0.1:11434` | Where the local model's Ollama answers |
| `VEILGATE_SESSIONS` / `VEILGATE_SESSION_TTL` | `1` / `86400` | Session API for the integrations (`/veil/mask`, `/veil/unmask`), sessions dropped after this many idle seconds |
| `VEILGATE_JOURNAL` | `1` | Keep session tables across restarts, encrypted with a key in the OS keystore. `0` keeps them in memory only |
| `VEILGATE_RESTORE_TOOLS` | empty | Tools whose call arguments get real values back, comma-separated, or `*` for all. By default every tool call keeps labels (see SECURITY.md) |
| `VEILGATE_LLM_ON_FAILURE` | `block` | When the local model does not answer: `block` refuses the request (503), `rules` continues with the rules alone |
| `VEILGATE_CACHE_SIZE` | `4096` | Detection cache; `0` on a proxy shared by several people |
| `VEILGATE_MAX_CHARS` | `1000000` | Largest request, in characters of text |
| `VEILGATE_TIMEOUT` | `600` | Seconds to wait for the upstream API |
| `VEILGATE_DEMO` | `0` | `1` serves the demo page. It calls upstream with the server's own `ANTHROPIC_API_KEY`, without authentication: turn it on only on a developer's machine |
| `VEILGATE_DEMO_MODEL` | `claude-haiku-5-5` | Model used by the demo page |

Each response carries an `x-veilgate-masked` header with the count per type. Logs carry
counts and timings, never values.

## Claude Code mod, hooks and clients

These are read by the Claude Code mod, the Cowork hooks, the `mask`/`unmask`/`clip` commands
and the Cowork file server, not by the proxy itself.

| Variable | Default | Meaning |
|---|---|---|
| `VEILGATE_URL` | `http://127.0.0.1:8787` | Where the mod, hooks and commands reach the veilgate server |
| `VEILGATE_ALLOW_OFF` | unset | `1` lets the employee switch the Claude Code mod off with `/veil off`. Leave unset for a control |
| `VEILGATE_ALLOW_SHELL` | unset | `1` lets the Cowork hook allow shell commands. Their output reaches Claude unmasked |
| `VEILGATE_SESSION` | `veilgate-cli-default` | Session name used by `veilgate mask`, `unmask` and `clip` |
| `VEILGATE_ROOTS` | unset | Folders the Cowork file server may open, separated by `:` (`;` on Windows). `veilgate setup --root` writes it |


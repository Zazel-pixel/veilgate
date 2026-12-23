# Integrations

All integrations use the same detection engine. Pick the one that matches how people
reach the model.

| You use the model through | Integration | Effort to set up | Status |
|---|---|---|---|
| Your own code, Anthropic API | [Proxy](#proxy) | change one base URL | tested, incl. against the Anthropic API |
| Your own code, OpenAI-format API (OpenAI and compatible providers) | [Proxy](#proxy) | change one base URL | passes the conformance kit; **not checked against the real API yet** |
| Your own code, Gemini API | [Proxy](#proxy) | change one base URL | passes the conformance kit; **not checked against the real API yet** |
| Python code | [Library](#python-library) | `from veilgate import Veil` | tested |
| Any web chat (ChatGPT, Gemini, claude.ai) | [Clipboard](#clipboard-and-command-line) | two keyboard shortcuts | tested on Linux (Wayland) and Windows 11 (virtual machine); macOS not tried on a real machine yet |
| Claude Code | [Mod](#claude-code-mod) | one flag or one folder | tested, incl. a live file write |
| Claude Cowork | [MCP file tools and plugin](COWORK.md) | administrator settings, then one plugin | files protected, tested live; typed messages not maskable in Cowork |
| claude.ai in Chrome | [Browser extension](#browser-extension-prototype) | load unpacked | **prototype: works on a test page, not tried on claude.ai, long pastes not masked** |

Every integration except the library needs the local server:

```bash
uv run veilgate            # http://127.0.0.1:8787
```

For detection beyond the rules (names typed in lowercase, names in English sentences,
names alone in JSON), add a local model (see [Local model](#local-model-detection)).

## Proxy

For applications calling a model's API. Point the client's base URL at veilgate
(`http://127.0.0.1:8787`); each request is masked as a whole and nothing is kept
afterwards. The client keeps sending its own API key, which veilgate forwards unchanged.

| API | Paths veilgate proxies | Upstream setting |
|---|---|---|
| Anthropic Messages | `/v1/messages`, `/v1/messages/count_tokens` | `VEILGATE_UPSTREAM` |
| OpenAI chat format | `/v1/chat/completions` | `VEILGATE_UPSTREAM_OPENAI` |
| Gemini | `/v1beta/models/{model}:generateContent`, `:streamGenerateContent?alt=sse`, `:countTokens` (and the same under `/v1`) | `VEILGATE_UPSTREAM_GEMINI` |

Any other path answers 404 rather than being forwarded unread. In particular the OpenAI
Responses API (`/v1/responses`) keeps conversation state on the provider's side, which
veilgate cannot inspect. Gemini streaming needs `?alt=sse`. Images, audio and files are
refused by default, in every format.

Each format passes the same conformance kit (`tests/test_conformance.py`): nothing real in
what the fake provider receives, plain and streamed answers restored, tool calls restored
only for allowed tools, failures refused, unknown fields and content refused. The attack
suite (`tests/test_attacks.py`) runs on all three. Only the Anthropic format has been
checked against the real API. See the [developer guide](DEVELOPERS.md).

## Python library

No server, no network:

```python
from veilgate import Veil

veil = Veil()  # one token table per conversation
prompt = veil.mask("Écris à Paul Girard (paul.girard@exemple.fr).")
# 'Écris à <PERSON_1> (<EMAIL_1>).'  -> send this to any model, any provider
answer = veil.unmask("Bonjour <PERSON_1>, …")
```

`Veil(...)` takes the detector's options: `entities`, `allow_list`, `sentence_start`,
`llm`.

## Clipboard and command line

For people who only have a web chat: ChatGPT, Gemini, claude.ai or any other. It depends on
no page's structure, so it keeps working when a site changes. Its guarantee is "with the
user's help": veilgate protects what the user passes through the shortcut, and nothing
they type or paste directly. The server keeps a session's token table, so the same person
keeps the same label from one message to the next.

1. Copy the text you want to send.
2. Run `veilgate clip mask`. The clipboard now holds the masked text.
3. Paste it into the chat.
4. Copy the answer, run `veilgate clip unmask`, paste the restored answer where you need it.

`veilgate clip mask` and the other commands start the server if it is not running.

The commands read the session API's secret from the `token` file in your veilgate folder,
which the server creates at its first start. Bind both to keyboard shortcuts so this takes
two keystrokes. A message says how many values were masked, or what went wrong; on an
error the clipboard is left as it was.

- **Windows:** nothing to set up. The icon near the clock (`veilgate tray`, started at
  login) owns **Ctrl+Alt+M** and **Ctrl+Alt+R**, and says what happened in a small window
  of its own, which "Do not disturb" does not hide. If another program already uses a
  shortcut, it says so and the icon's menu does the same job. The clipboard goes through
  Windows itself; restored text, which holds real values, is kept out of the clipboard
  history (Win+V) and of its cloud copy. Ctrl+Alt+M also takes one file copied in Explorer.
- **macOS:** in the Shortcuts app, create a shortcut with the action *Run Shell Script*
  holding `/path/to/veilgate clip mask`, then in its details choose *Add Keyboard
  Shortcut*. Do the same for `clip unmask`.
- **Linux (GNOME):** *Settings → Keyboard → Custom Shortcuts*, with the commands
  `veilgate clip mask` and `veilgate clip unmask` (use the full path from `which veilgate`).

Tried on Linux (Wayland) and Windows 11. The macOS path passes automated tests with the
clipboard programs replaced by fakes; it has not been tried on a real machine yet.

Files, as copies next to the original, which never changes:

```bash
veilgate file mask contrat.docx          # contrat (masked).txt
veilgate file unmask "reponse.txt"       # reponse (restored).txt
```

The copy's name is masked too when it holds a name. Word, Excel and PowerPoint files come
out as text, without their pictures. PDF and images are refused: veilgate cannot read them.

Pipes work too, in UTF-8:

```bash
veilgate mask   --session contrat-dupont < brief.txt > brief.masked.txt
veilgate unmask --session contrat-dupont < answer.txt
```

Use one `--session` per conversation to keep token tables apart. Sessions are dropped after
24 hours without use. They survive a restart through an encrypted journal, never written
in clear (see [SECURITY.md](../SECURITY.md#session-mode)).

Clipboard tools: none needed on Windows, `pbcopy` and `pbpaste` on macOS, `wl-clipboard` on
Wayland, `xclip` on X11.

## Claude Code mod

A company-controlled private mode for Claude Code, in
[`integrations/claude-code-mod`](../integrations/claude-code-mod).

- Everything entering the conversation on the user side is masked before the model reads
  it: your prompts, tool results (files read, command output), attachments.
- The system prompt is masked too. It carries `CLAUDE.md`, memory and environment details.
  The working directory's path is left as is, so that file tools keep working: a folder
  named after a person (`Clients/Hélène Dupuis/`) reaches Claude in clear. Work from a
  folder whose name holds no personal data.
- Real values go back only where the user owns the result: file writes inside the working
  directory (Write, Edit, MultiEdit, NotebookEdit) and local reads (Read, Glob, Grep).
  Shell, web and MCP calls keep labels. The administrator can add tools with
  `VEILGATE_RESTORE_TOOLS`.
- The model is told how labels work, so it writes files with the file tools rather than
  through shell redirection.
- The transcript on screen shows real values. The stored conversation keeps labels.
- Images and documents are withheld: veilgate cannot read them.
- The Claude desktop app also hands its Code sessions the Cowork file tools (`veil_read`,
  `veil_write`…). They keep another label table, so the add-on holds that MCP server back
  and refuses calls to its tools.
- It refuses rather than leaks. A server that does not answer or reports itself degraded
  stops prompts. Masking that fails withholds the content, system prompt included. A lost
  label table or an unknown label refuses writes and asks for a new conversation.
- A second check does not depend on the add-on. If a Claude update stops loading it, prompts
  would leave in clear. So `veilgate setup` also declares a hook, `veilgate hook addon`, in
  Claude Code's settings (`UserPromptSubmit`). The add-on leaves a mark for each prompt, the
  hook uses it up, and without a mark the prompt is blocked. It blocks too when veilgate is
  missing or fails (`onFailure: "block"`, which needs Claude Code 2.1.295 or later).
- That check proves the add-on is running, not that all of it still works, and it does
  nothing where hooks are turned off (`disableAllHooks`). `veilgate doctor` reports both a
  missing hook and that setting.
- `/veil` shows the status. Employees cannot switch it off unless the administrator sets
  `VEILGATE_ALLOW_OFF=1`.

Load it for one session:

```bash
claude --plugin-dir /path/to/veilgate/integrations/claude-code-mod
```

In a live run, the model was asked to create `note.txt` containing "Rappeler Paul Girard au
06 12 34 56 78" and then to repeat the name. It answered `<PERSON_6>`, so it never saw the
name, while the file on disk received the real name and number.

What it cannot cover: web pages fetched by server-side tools, and a script the model
writes into a file (where labels become real values) and then runs.

## Browser extension (prototype)

[`integrations/browser-extension`](../integrations/browser-extension) is a Chrome
(Manifest V3) extension for claude.ai:

- When you press Enter or Send, it replaces the composer's text with the masked version
  before claude.ai sends it. If the server does not answer, nothing is sent.
- It restores tokens in the page as answers arrive. Only the display changes: claude.ai
  stores tokens.

To try it: `chrome://extensions` → *Developer mode* → *Load unpacked* → that folder. Then
allow its origin on the server, since veilgate refuses browser origins it does not know:

```bash
VEILGATE_ALLOWED_ORIGINS=127.0.0.1,localhost,::1,chrome-extension://<extension id> uv run veilgate
```

An extension cannot read the token file the session API requires. Open the extension's
service worker console and store its content once:
`chrome.storage.local.set({ token: "<content of ~/.config/veilgate/token>" })`.

It relies on claude.ai's page structure, which is not a public interface and changes
without notice. Treat it as a starting point.

**Tested on 10 December 2026**, in Chromium, on a local test page that loads `content.js`
and `background.js` unchanged, with a stand-in for the extension API. A local relay stood in
for the extension's worker: it forwarded each call to a real veilgate server with a
`chrome-extension://` origin, which the server accepted.

- Enter and the Send button both send the masked text (`Rappelle <PERSON_1> au
  <PHONE_1>, mail <EMAIL_1>`).
- An answer streamed five characters at a time is shown with the real values.
- With the server stopped, neither Enter nor Send sends anything. The text stays in the
  composer and a banner says why.

**Not tested, so not claimed:**

- A real extension worker calling veilgate. A page calling it directly failed: the
  browser sent a CORS preflight (`OPTIONS`), which carries no token, and veilgate answered
  401. Whether Chrome sends a preflight for an extension with `host_permissions` was not
  checked.

- claude.ai itself: the selectors (`div[contenteditable]`, a button labelled *Send*) and
  whether claude.ai's editor accepts the Enter key the extension sends after masking. If
  it does not, the message is masked but never sent: nothing leaks, but it does not work.
- **Long pasted text.** claude.ai turns a long paste into an attachment, and the
  extension only reads the composer. Expect that text to be sent unmasked.
- Uploaded files and edited earlier messages.
- Whether restored values survive when claude.ai redraws the page.

## Local model detection

```bash
VEILGATE_LLM=ollama:qwen3:8b uv run veilgate
```

A local model reads each text and lists people and street addresses. Its answer is never
trusted as is:

- A name is kept only if it occurs in the text.
- An answer that runs past a name is cut back to the name.
- An address must contain a number.

Emails, phones, IBANs and ID numbers stay with the validated patterns. If the model is
unavailable, veilgate refuses the request (HTTP 503) rather than send text checked by the
rules alone. Set `VEILGATE_LLM_ON_FAILURE=rules` to fall back to the rules instead. Latency rises from
milliseconds to a fraction of a second per new text, and the cache absorbs repeated history.
Measured effect: [eval/RESULTS.md](../eval/RESULTS.md).

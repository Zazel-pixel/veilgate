# veilgate

**Use Claude on files and messages that hold personal data, without sending that data to
Claude.**

[Lire en français](README.fr.md)

[![ci](https://github.com/Zazel-pixel/veilgate/actions/workflows/ci.yml/badge.svg)](https://github.com/Zazel-pixel/veilgate/actions/workflows/ci.yml)
[![license: Apache 2.0](https://img.shields.io/badge/license-Apache_2.0-blue.svg)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/flow-dark.svg">
  <img alt="You write a real name. veilgate, on your computer, replaces it with a label. Claude only reads the label. The answer and your files get the real name back." src="docs/img/flow-light.svg">
</picture>

veilgate runs on your computer. Before a message or a file reaches Claude, it replaces
names, emails, phone numbers, IBANs, street addresses and French social security and SIRET
numbers with labels. Claude works with the labels, and the real values come back on your
screen and in the files Claude writes.

```console
$ echo "Rappelle Marie Lefèvre au 06 12 34 56 78, marie.lefevre@orange.fr." | veilgate mask
Rappelle <PERSON_1> au <PHONE_1>, <EMAIL_1>.
```

Detection is tuned for French and runs locally, with no external service. It misses some
values, mostly names: [see how many](#how-much-gets-through) before you rely on it.

## Where it works

| You use | veilgate provides | Tested so far |
|---|---|---|
| **Claude Code** | an add-on that masks typed messages, files read, command output and the system prompt, and writes real values to files. If the add-on stops loading, messages are blocked | live on Linux, not yet confirmed on Windows |
| **Claude Cowork** | file tools that show Claude masked files. Messages you type are **not** masked | live on Linux. Needs [administrator settings](docs/COWORK.md) to be a real control |
| **The Claude API** | a local proxy: change one base URL | live, plain and streamed, with tool calls |
| **OpenAI-format and Gemini APIs** | the same proxy | automated checks only, never against the real APIs |
| **Any web chat** (ChatGPT, Gemini, claude.ai) | two keyboard shortcuts: mask the clipboard before pasting, restore the answer after | Linux, and Windows 11 in a virtual machine. Not on macOS |
| **claude.ai in Chrome** | an extension | prototype, tried on a test page only |

On Windows, an icon near the clock shows whether veilgate is protecting you, and a
right-click makes a masked copy of a file. Setup for each integration:
[docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).

## Install

**On Windows, with the installer.** Per user, without admin rights; Python is not needed.
Download `veilgate-setup-<version>-windows.exe` from the
[latest release](https://github.com/Zazel-pixel/veilgate/releases/latest). It is not signed,
so Windows warns on first launch: **More info**, then **Run anyway**.
[docs/INSTALL.md](docs/INSTALL.md) covers employees, silent installs and the settings an
administrator can impose. There is no installer for macOS or Linux yet.

**With Claude Code.** Paste this into a Claude Code session:

> Read https://github.com/Zazel-pixel/veilgate/blob/main/docs/INSTALL-WITH-CLAUDE.md and
> install veilgate on this computer by following it. Ask me before changing any setting.

**From source, by hand**, with [Git](https://git-scm.com/downloads) and
[uv](https://docs.astral.sh/uv/getting-started/installation/):

```bash
git clone https://github.com/Zazel-pixel/veilgate && cd veilgate
uv sync --all-extras
uv run veilgate setup --dry-run --no-claude-desktop   # shows what would change
uv run veilgate setup --no-claude-desktop             # start at login, Claude Code add-on
uv run veilgate doctor                                # checks the result
```

Restart Claude Code afterwards. `uv run veilgate setup --remove` undoes the setup; run it
before deleting the folder, or Claude Code will block every message.

To use only the proxy, start it with `uv run veilgate` and point your client at
`http://127.0.0.1:8787`. An example is in [docs/DEVELOPERS.md](docs/DEVELOPERS.md).

## How much gets through

Each set below was measured once, before anything was changed for it. All values are fake,
and none of the documents were written by veilgate's author. A value leaked when it reached
the model whole.

| Test set | Values leaked, default level | Documents with at least one leak | Presidio alone, values leaked |
|---|---|---|---|
| 300 French office documents, current detection | **7.3 %**<!-- claim:first-look-sealed2 --> | 14.0 %<!-- claim:first-look-docs-sealed2 --> | 37.8 %<!-- claim:leak-presidio-sealed2 --> |
| 300 French office documents, previous detection | 4.7 %<!-- claim:first-look-sealed --> | 12.0 %<!-- claim:first-look-docs-sealed --> | 33.2 %<!-- claim:leak-presidio-sealed --> |
| 2,000 short sentences full of foreign names and formats, previous detection | 44.0 %<!-- claim:first-look-public --> | 45.4 %<!-- claim:first-look-docs-public --> | 51.7 %<!-- claim:leak-presidio-public --> |

The two office sets were written by AI agents that never saw the code; the third is a sample
of a public corpus by ai4privacy. After the detection was improved using that corpus, it
leaked 18.1 %<!-- claim:leak-standard-public -->, a figure that is no longer blind.

On the first set, almost everything that got through was a person's name: typed in
lowercase, placed in a form field, or of Slavic or African origin. Emails, phone numbers,
IBANs, social security and SIRET numbers were all masked. Two stricter levels lower the
leak on that set:

- `standard+list`, with a list of your clients: 3.0 %<!-- claim:leak-list-sealed2 --> when
  half of the names were listed.
- `thorough`, with a local AI model through Ollama: 3.1 %<!-- claim:leak-thorough-sealed2 -->,
  at about half a second per document on a desktop GPU.

Sample sizes, intervals and the commands to reproduce each figure are in
[docs/EVIDENCE.md](docs/EVIDENCE.md). The history of the test sets, regressions included, is
in [eval/HISTORY.md](eval/HISTORY.md).

## What it does not do

- **It does not anonymize.** The labels can be reversed on your computer, so under the GDPR
  the data stays personal. A description can also identify someone without naming them. You
  still need a legal basis and a data-processing agreement with Anthropic.
- **It does not mask what you type in Cowork.** Put personal data in files there, or use
  Claude Code.
- **It does not read images or PDF files.** They are withheld. The text of Word, Excel and
  PowerPoint files is masked through the Cowork file tools and the file commands only.

[docs/STATUS.md](docs/STATUS.md) lists what works, what does not and what is untested. The
[security model](SECURITY.md) explains what veilgate guarantees and why.

## Documentation

| Page | What it covers |
|---|---|
| [Install](docs/INSTALL.md) | Employees, administrators, building the installers |
| [Integrations](docs/INTEGRATIONS.md) | Claude Code, Cowork, APIs, clipboard, extension, local model |
| [Configuration](docs/CONFIGURATION.md) | Every setting, and how to lock them |
| [How it works](docs/HOW-IT-WORKS.md) | Labels, streaming, detection levels, the client list |
| [Developers](docs/DEVELOPERS.md) | API example, Docker, tests |

## License

[Apache License 2.0](LICENSE). Copyright 2026 Zazel. See [NOTICE](NOTICE).

The first-name list comes from the INSEE *Fichier des prénoms* (édition 2023), under the
Licence Ouverte 2.0. The French language model, spaCy's `fr_core_news_md`, is a separate
work under the LGPL-LR. `uv sync` downloads it, and the installers include it.
Installed builds carry the licenses of the packages they include in `_internal/licenses/`.

veilgate is an independent project, not affiliated with Anthropic, OpenAI or Google.

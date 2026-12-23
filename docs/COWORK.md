# veilgate for Claude Cowork: administrator guide

Cowork works on the files of folders the employee shares with it. veilgate makes Claude see
those files with personal data replaced by labels (`<PERSON_1>`), while the files on disk
keep, and receive, the real values.

**Status:** Cowork protection is active only once the administrator has turned off Cowork's
own file tools ([below](#what-the-administrator-must-do)). File protection was tested live in
Cowork on Linux (30 November 2026). What the
employee types is not protected, because Cowork runs no plugin code. The administrator
settings below have not yet been tried on a managed Windows or Mac fleet.

## How it works

```
 shared folder (real values)                       Claude (labels only)
        │                                                  ▲
        ▼                                                  │
 veilgate MCP server, on the laptop ── veil_read ─────────┘
   detects and masks; restores        ◄── veil_write / veil_edit (labels)
   labels when writing
```

- **veilgate's MCP server replaces Cowork's file tools.** It runs on the employee's
  computer, with the detection engine in the same process. It needs no network, so
  Cowork's sandbox, which cannot reach the computer's local addresses, does not matter.
- **Reading** returns the file masked. **Writing and editing** put real values back. A
  label the server never issued is refused, so a file never receives a literal
  `<PERSON_1>` or someone else's name.
- **Edits are exact.** Claude gives the passage as it saw it, labels included. veilgate
  finds it in the masked view and changes only the matching characters of the real file,
  so another spelling of the same name elsewhere is left as it was.
- **Only listed folders** are reachable. Symbolic links and `..` cannot escape them.
- **Word, Excel and PowerPoint files are read as text**, masked, and never written: Claude
  is told how many pictures it is not seeing. Text files keep their encoding and line
  endings when Claude edits them, old Windows ones included.
- **PDF, images and old Office files (.doc, .xls, .ppt) are not shown.** veilgate cannot
  read them, so it refuses them rather than let them through.

## The rule to deploy with

Cowork protects files, not what the employee types. In our tests it ran no code from
plugins: neither settings hooks nor mod modules (see the table below). So:

- **Work that involves personal data in the chat goes to Claude Code with the veilgate mod**
  ([INTEGRATIONS.md](INTEGRATIONS.md#claude-code-mod)), which masks typed messages too.
  That was tested live.
- **Cowork is for working on files**, through veilgate's file tools. Employees put
  personal data in a file of the shared folder, never in a chat message.
- Training says why, in one sentence: Cowork sees whatever is typed, as typed.

This changes when Cowork runs plugin code; a request to Anthropic is drafted in
[docs/anthropic-request.md](anthropic-request.md).

## What the administrator must do

The control rests on four settings in the Claude desktop app's managed configuration,
delivered through MDM, a local configuration file or the Admin Console. The key names
below come from Anthropic's configuration reference for Claude Desktop. Check them, and
the exact value format, against the reference for your version before deploying: these
settings have not been tested yet.

| Setting | Value | Why |
|---|---|---|
| `disabledBuiltinTools` | the file tools (Read, Write, Edit, MultiEdit, NotebookEdit, Glob, Grep) and the shell (Bash) | Otherwise Claude can read files in clear, bypassing veilgate. **This is the control.** |
| `managedMcpServers` | the `veilgate` server: command `veilgate mcp`, `VEILGATE_ROOTS` set to the shared folders | Gives Claude veilgate's file tools instead. Set its tool policy to "allow" |
| `allowedWorkspaceFolders` | the same folders as `VEILGATE_ROOTS` | Cowork and veilgate agree on what can be reached |
| `userPluginUploadsEnabled`, `userPluginMarketplacesEnabled` | `false` | Employees cannot add a plugin that brings file tools back |

Then install the `veilgate-cowork` plugin
([`integrations/cowork-plugin`](../integrations/cowork-plugin)) for the organization. It
adds a skill that teaches Claude to work with labels, and two hooks:

- one blocks a typed message containing personal data and tells the employee to put the
  data in a file of the shared folder instead.
- one refuses Cowork's built-in file tools and shell.

**Do not rely on the hooks.** In a live test on 30 November 2026 (Claude desktop app on
Linux), Cowork loaded the plugin's skill but ran neither hook: a log written by each hook
stayed empty, and a typed name and email reached Claude in clear. The settings above are
the control. The hooks stay in the plugin in case a later Cowork version runs them.

## Posture profiles

| Profile | For | What changes |
|---|---|---|
| **Strict** (recommended) | client, HR, health or financial files | All of the above. No shell: Cowork cannot run code. Load the client list as a dictionary (`VEILGATE_DICTIONARY` in the MCP server's environment): listed names never leaked in our tests. |
| **Standard** | teams that need Cowork to run code | Bash stays on (`VEILGATE_ALLOW_SHELL=1` for the hook). **Code run in the sandbox reads files in clear and its output reaches Claude unmasked.** Use only on folders without personal data. |
| **Developer** | the team running veilgate | Custom recognizers for internal identifiers, a local model (`VEILGATE_LLM=ollama:qwen3:8b`), the proxy. See [INTEGRATIONS.md](INTEGRATIONS.md). |

## What it does not protect

- **What the employee types.** Cowork did not run the prompt hook in our test, so a name
  typed in the chat reaches Claude in clear. The skill tells Claude not to repeat such
  values and to remind the employee to use a file instead. Training does the rest.
- **Connectors** (mail, drives, calendars). They bring their content to Claude without
  passing through veilgate.
- **File names and paths.** Before showing a folder, veilgate reads its text files (up to
  50 files, 1 MB) to learn the names they contain. A known full name's surname is then
  masked in file names too (`contrat-dupuis.txt` is shown as `contrat-<PERSON_1>.txt`).
  A name that appears only in a file name, and in no content, needs the dictionary. A
  surname that is also a common first name (Martin, Bernard, Girard) is not, since it may
  be someone else. A name the employee types in the chat, file names included, reaches
  Claude unless the prompt hook runs.
- **Detection gaps.** Measured leak rates are in [eval/RESULTS.md](../eval/RESULTS.md). A
  description can identify someone without naming them.
- **The label table** lives in the MCP server's memory, one per running server. When the
  desktop app restarts it, the labels of earlier conversations can no longer be restored,
  and writes using them are refused. The encrypted journal that keeps the other
  integrations' tables across a restart does not cover the Cowork file tools yet: several
  of their servers can run at once, and one file needs one writer.

## Installing the command

The installer does this for the employee: see [INSTALL.md](INSTALL.md). It registers the
MCP server in the Claude desktop app and starts it with the session. Without the installer,
developers can install the command with `uv`:

```bash
uv tool install "veilgate[mcp] @ git+https://github.com/Zazel-pixel/veilgate" \
  --with "fr_core_news_md @ https://github.com/explosion/spacy-models/releases/download/fr_core_news_md-3.8.0/fr_core_news_md-3.8.0-py3-none-any.whl"
```

This puts `veilgate` in the user's own tool folder, without admin rights. The second line
adds the French language model, which is not on PyPI. The repository must be reachable from
the computer.

## What a live test showed (30 November 2026)

Run with the MCP server and the plugin on the Claude desktop app for Linux, on a folder of
fake contracts:

| Check | Result |
|---|---|
| Claude reads a contract | labels only, every contact detail masked |
| Claude writes and edits a file | the file on disk receives the real name and email |
| File names | `contrat-dupuis.txt` shown as `contrat-<PERSON_1>.txt` from the first listing |
| Guessing the client | Claude says it cannot, and will not try |
| The skill | loaded, and Claude follows it |
| The prompt hook | **did not run**: a typed name and email reached Claude |
| The tool hook | **did not run**. Claude refused the built-in reader because the skill said so |
| A mod module (`prompt.submit`), uploaded as a plugin and saved as a mod | **did not run**: a probe that adds a marker to every prompt added nothing, while the same probe worked in Claude Code |
| Built-in reader without the admin setting | read the file in clear in a first run, after the user granted folder access |

Two upload constraints found on the way: a skill's `description` may not contain angle
brackets, and the plugin archive must have `.claude-plugin/` at its root.

## Checking it works

1. In Cowork, share a folder holding a test file with a fake name and phone number.
2. Ask Claude to summarize the file. The answer shows labels such as `<PERSON_1>`.
3. Ask it to write a reminder to that person into a new file. Open the file: it holds
   the real name.
4. Type a fake name in the chat. The message is blocked, if Cowork runs the hooks.
5. Ask Claude to read the file with its own tools or the shell. It must refuse or fail.

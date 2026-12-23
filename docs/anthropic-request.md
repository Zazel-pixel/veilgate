# Draft: request to Anthropic

To post, if you choose, as an issue on https://github.com/anthropics/claude-code/issues.
Nothing here has been posted.

---

**Title:** Cowork: run plugin hooks (at least UserPromptSubmit) so privacy filters can work

**What happens**

Cowork loads a plugin's skills and MCP servers but runs none of its code hooks. Claude
desktop app on Linux, 30 November 2026:

1. A plugin with `hooks/hooks.json` declaring `UserPromptSubmit` and `PreToolUse` command
   hooks. Each hook appends a line to a log file before doing anything else. After several
   prompts and built-in tool calls in Cowork, the log is empty.
2. A plugin whose `hooks/hooks.json` names a function-hook module
   (`{ "modules": ["./register.ts"] }`) with an `on('prompt.submit', …)` hook that appends a
   marker to the prompt. Uploaded through Customize, then saved from a `.plugin` file. In
   Cowork the model never sees the marker. The same plugin, loaded in Claude Code with
   `--plugin-dir`, adds it every time.

Skills from both plugins load and are followed.

**Why it matters**

Companies want to use Cowork on files that contain personal data without sending that data
to the model. A local filter can do it for files today: an MCP server that masks names,
emails and account numbers on read and restores them on write, with Cowork's built-in file
tools turned off by the administrator. What it cannot do is see the employee's typed
message. A name typed in the chat goes to the model in clear, and there is no extension
point to stop it. Claude Code offers one (`UserPromptSubmit`, and `prompt.submit` for
mods), so the same filter works there.

**What would solve it**

Any of these, in order of preference:

1. Run plugin hooks in Cowork as Claude Code does, including `UserPromptSubmit` (block or
   rewrite) and `PreToolUse`.
2. Run function-hook modules (mods) in Cowork, so `prompt.submit` and `session.append` can
   rewrite what enters the conversation.
3. At least an administrator setting that sends each prompt to a local command or MCP tool
   for approval before it leaves the machine.

Related public reports: issues about Cowork not running `hooks.json` (April and May 2026).

The filter used for these tests is open source: https://github.com/Zazel-pixel/veilgate

# veilgate for Claude Code

A company-controlled private mode. The model reads `<PERSON_1>` where you wrote a name.
Your screen shows the real name, and files Claude writes inside your project folder get
it too. Shell commands, web and MCP calls keep the labels, so nothing personal can be
sent out through them.

If the local server is not running, the mod starts it (the command `veilgate setup` wrote to
`command.json` in your veilgate folder) and your first message waits for it. Windows can
hold back programs started at login for two minutes; this is why.

It refuses rather than leaks. If the local veilgate server is down or degraded, your
message is not sent; if the conversation's label table is lost, writes are refused and
you are asked to start a new conversation. Images and documents are withheld, because
veilgate cannot read them. Employees cannot switch it off unless the administrator allows
it (`allow_off`).

If a Claude update stops this mod from loading, a hook that `veilgate setup` declares in
Claude Code's own settings blocks your messages and says so. Loaded with `--plugin-dir`
alone, as below, the mod does not have that second check.

The mod reads the administrator's `policy.toml` itself. For `allow_off`, `url` and
`restore_tools`, a locked policy value wins over the environment. When a policy file
exists, the mod sends nothing until the server reports that same file in `/healthz`, and a
policy line it cannot read stops it too. See
[docs/CONFIGURATION.md](../../docs/CONFIGURATION.md#the-administrators-policy).

```bash
uv run veilgate &                                   # the local server
claude --plugin-dir integrations/claude-code-mod    # Claude Code with the mod
```

`/veil` shows the status. Settings, limits and deployment:
[docs/INTEGRATIONS.md](../../docs/INTEGRATIONS.md#claude-code-mod).

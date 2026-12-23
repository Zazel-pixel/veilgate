# veilgate for Claude Cowork

Claude Cowork reads and writes the files of a shared folder. This plugin makes it do so
through veilgate: Claude sees `<PERSON_1>` where a file says "Paul Girard", and the files
it writes get the real name on disk. The detection runs on the employee's computer.

The plugin bundles the veilgate MCP file tools, a skill that teaches Claude to work with
labels, and two hooks: one blocks typed messages that contain personal data, the other
refuses Cowork's built-in file tools. Hooks are a second line of defense only: the
administrator must also turn the built-in tools off. Setup and the configuration levels:
[docs/COWORK.md](../../docs/COWORK.md).

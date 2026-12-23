# Installing veilgate from Claude Code

This page is written for Claude Code, at the request of the person whose computer it is. It
installs veilgate from source, for that person only, without admin rights. A person can also
follow it by hand.

Before starting, tell the person what the setup changes and get their agreement:

- a program folder, `veilgate`, in their home folder (about 500 MB
  with its Python packages, plus 100 MB for Python itself);
- veilgate starts at login and listens on `127.0.0.1:8787`, on this computer only;
- the Claude Code add-on and one hook are added to `~/.claude/settings.json`, which is backed
  up first. From then on, Claude Code refuses to send a message when veilgate is not running.

## 1. Check the tools

```
git --version
uv --version
```

If one is missing, ask the person before installing it, then open a new terminal:

| System | Git | uv |
|---|---|---|
| Windows | `winget install --id Git.Git -e` | `winget install --id astral-sh.uv -e` |
| macOS | `xcode-select --install` | `brew install uv` |
| Linux | the distribution's package | `pipx install uv` |

Other ways: [Git](https://git-scm.com/downloads),
[uv](https://docs.astral.sh/uv/getting-started/installation/). Python is not needed: uv
downloads it.

## 2. Download and prepare

From the home folder. If a `veilgate` folder already exists there, stop and ask.

```
git clone https://github.com/Zazel-pixel/veilgate
cd veilgate
uv sync --all-extras
```

The last command downloads a few hundred megabytes and can take several minutes.

## 3. Show, then apply

```
uv run veilgate setup --dry-run --no-claude-desktop
```

Show the person what it prints. When they agree:

```
uv run veilgate setup --no-claude-desktop
uv run veilgate start
uv run veilgate doctor
```

`doctor` checks the installation with a real masking and says what to do about each problem.
Do not report success while it prints a `[fail]` line. Do not work around a refusal by
turning a protection off.

`--no-claude-desktop` leaves Claude Cowork alone. Cowork needs administrator settings before
veilgate protects anything there: see [COWORK.md](COWORK.md).

## 4. Restart Claude Code

Tell the person, before ending the reply, that **this session may now refuse their messages**
with "the veilgate add-on is not running". It started before the add-on was installed. They
quit Claude Code, open it again and type `/veil`, which must say that the private mode is on.

To try it: ask Claude to write a file reminding to call "Paul Girard". The file holds the real
name, and Claude only sees `<PERSON_1>`.

Say this too: veilgate misses some values, mostly names
([how many](../README.md#how-much-gets-through)).

## Update

```
git pull
uv sync --all-extras
uv run veilgate stop
uv run veilgate setup --no-claude-desktop
uv run veilgate start
```

Then restart Claude Code.

## Remove

In this order. Deleting the folder first would leave Claude Code blocking every message.

```
uv run veilgate stop
uv run veilgate setup --remove
```

Then restart Claude Code and delete the `veilgate` folder.

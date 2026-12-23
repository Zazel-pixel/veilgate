# Installing veilgate

veilgate installs for one user, without admin rights. With the installer nothing else is
needed: no Python, no terminal, no network once installed.

Download the Windows installer from the
[latest release](https://github.com/Zazel-pixel/veilgate/releases/latest). For macOS and Linux
no installer is published yet: install [from source](../README.md#install), or build the
archive with the `release` workflow. The macOS and Linux steps below are for that archive,
which has never been tried on a real Mac.

## For employees

**Windows**

1. Run `veilgate-setup-<version>-windows.exe`.
2. The installer is not signed yet, so Windows may show "Windows protected your PC". Go on
   only if the file came from your IT team or from this project's release page: click
   **More info**, then **Run anyway**.
3. Keep **Start at login** ticked. Tick **veilgate file tools for Claude Cowork** if you
   use Cowork, and choose the folder. They protect that folder only once your
   administrator has turned off Cowork's own file tools ([COWORK.md](COWORK.md)); until
   then, Cowork can still read it in clear.
4. Restart Claude Code and the Claude desktop app.

**macOS**

1. Open `veilgate-<version>-macos-arm64.tar.gz`, then double-click `install.command`.
2. The installer is not signed yet, so macOS may refuse to open it. Go on only if the file
   came from your IT team or from this project's release page: right-click it, choose
   **Open**, then **Open** again.
3. Choose the folder to protect for Claude Cowork, or **Cancel** for none.
4. Restart Claude Code and the Claude desktop app.

**What you get:** veilgate starts with your session and runs in the background. On Windows,
a shield near the clock shows its state: blue when it protects, grey when it does not.
Windows 11 first hides it behind the **^** arrow; drag it next to the clock to keep it in
sight. Click it for the menu: mask, restore, start a new conversation, open your veilgate
folder, check the installation, quit.

For any web chat (ChatGPT, Gemini, claude.ai): copy your text, press **Ctrl+Alt+M** on
Windows, paste it into the chat; copy the answer, press **Ctrl+Alt+R**, paste it where you
need it. A file copied in Explorer works too: Ctrl+Alt+M puts its masked text on the
clipboard (text, CSV, Word, Excel, PowerPoint). To get a masked copy of a file instead,
right-click it, **Send to** → **veilgate - masquer** (on Windows 11, under **Show more
options**); **veilgate - restaurer** puts the real values back in an answer you saved.
On macOS, set the two shortcuts once in the Shortcuts app
([how](INTEGRATIONS.md#clipboard-and-command-line)). In Claude
Cowork, the protected folder's files reach Claude with personal data replaced by labels,
and files Claude writes get the real values. To add names that must always be masked, open
`dictionnaire-modele.xlsx` in your veilgate folder, fill it in and save it as
`dictionnaire.xlsx`:

| System | veilgate folder |
|---|---|
| Windows | `%APPDATA%\veilgate` |
| macOS and Linux | `~/.config/veilgate` |

The installer also adds the Claude Code add-on (veilgate's private mode) for your account:
every Claude Code session masks what it sends from then on. The server writes a log, counts
only, to `veilgate.log` in your veilgate folder.

**Something does not work?** On Windows, click the shield → **Vérifier l'installation**
(*Check the installation*); anywhere, run `veilgate doctor`. It checks the settings, the
server, a real masking, the dictionary, the start at login and the Claude Code add-on, and
says what to do about each problem. `veilgate start` starts the server when it is stopped.

**Claude Code says "the veilgate add-on is not running"?** Nothing was sent. Restart Claude
Code. If it comes back after a Claude update, install the latest veilgate. After an upgrade
of veilgate, sessions that were already open may show it until you restart them.

**Uninstall:** Windows, *Settings → Apps → veilgate → Uninstall*; it takes veilgate out of
the Claude apps, stops every veilgate process (the file tools the Claude apps run
included), then removes the program, the add-on, the token and the logs. macOS and Linux,
`veilgate setup --remove`, then delete the veilgate application folder. Your dictionary
stays. Do not just delete the program folder: Claude Code would then block every message,
until you remove the `veilgate` hook from `~/.claude/settings.json`.

## For administrators

**Silent install on Windows**, through your deployment tool:

```
veilgate-setup-<version>-windows.exe /VERYSILENT /SUPPRESSMSGBOXES /TASKS="autostart"
```

Add `/ALLUSERS` to install in Program Files for every user (needs admin rights). The
per-user setup (`veilgate setup`) still runs for the user who installs. For the others,
run `veilgate setup --root <folder>` at their first login, for instance from a logon
script.

**macOS and Linux:** run `install.sh --root <folder>` as the user, from your deployment
tool.

**Settings you can impose** go in a policy file that employees cannot change:
`C:\ProgramData\veilgate\policy.toml` on Windows, `/Library/Application
Support/veilgate/policy.toml` on macOS, `/etc/veilgate/policy.toml` on Linux. Deploy it
with your device management tool. The keys that matter for a company control:

```toml
dictionary = { value = ["C:\\Partage\\clients.xlsx"], locked = true }
user_dictionary = { value = false, locked = true }
allow_off = { value = false, locked = true }
restore_tools = { value = [], locked = true }
require_entities = ["PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER"]
min_level = "standard+list"
```

`dictionary` is your client list and other terms to mask always (.xlsx, .csv, .txt).
`user_dictionary = false` ignores employees' own dictionaries. `allow_off = false` keeps
employees from switching off the Claude Code add-on. `restore_tools = []` keeps real values
out of every tool call but file writes. `require_entities` makes `/healthz` fail when one of
these types is switched off. `min_level = "standard+list"` makes the client list mandatory;
`"thorough"` also adds a local model, on machines that can run it (see
[the detection levels](HOW-IT-WORKS.md#detection-levels)). On a test computer, `veilgate config explain` shows
each value and where it came
from.

The full list is in [CONFIGURATION.md](CONFIGURATION.md). For Claude Cowork, also apply
the Claude desktop app settings in [COWORK.md](COWORK.md#what-the-administrator-must-do):
they turn off Cowork's own file tools, which is what makes veilgate a control rather than
an option.

A checklist for trying it on a real Windows computer before rolling it out, with the
results of our own run: [WINDOWS-TEST.md](WINDOWS-TEST.md).

**Not yet available:** code signing (Windows SmartScreen and macOS Gatekeeper warn on first
launch), an MSI package, and a macOS build for Intel Macs.

## For developers

On Windows, building the installer (`packaging/veilgate.spec`) needs the Visual C++
runtime on the computer; a clean Windows does not have it. The installer carries its own
copy, and so does `uv sync`.

```bash
uv sync --all-extras
uv run veilgate                      # the server
uv run veilgate setup --dry-run      # what the setup would change
```

Build the executable yourself:

```bash
uv sync --all-extras --group build
cd packaging && uv run pyinstaller veilgate.spec --noconfirm --distpath ../dist/frozen
uv run python packaging/smoke_test.py dist/frozen/veilgate
```

The Linux build is about 410 MB and starts in about 3 seconds.

# The real Windows test

A checklist for installing veilgate on a real Windows computer, as an employee would.
Do every step on a **standard account** (not an administrator), take a screenshot of every
screen Windows or the installer shows, and fill in the results table at the end. CI already
installs, starts and uninstalls the program on a clean Windows runner; this test covers
what a runner cannot: SmartScreen, a real session, sign-out and in, Claude Code and Claude
Desktop as an employee uses them.

**You need:** the installer `veilgate-setup-<version>-windows.exe` and its
`SHA256SUMS-windows.txt`, downloaded **through the browser** from the `release`
workflow's artifacts on GitHub (a file copied any other way skips the "downloaded from the
internet" mark, and with it the warnings this test must record). Use Edge: in the first
run, Firefox left the file as an unfinished `.part` twice. Claude Code and the Claude
desktop app installed for that account.

## 1. Install

1. Check the file: in PowerShell, `Get-FileHash .\veilgate-setup-*.exe` must print the
   hash listed in `SHA256SUMS-windows.txt`.
2. Double-click the installer. Screenshot the SmartScreen warning, then **More info** →
   **Run anyway** (screenshot each).
3. Keep **Start at login** ticked. Tick **Protect a folder for Claude Cowork** and choose a
   test folder, such as `Documents\Cowork-test`.
4. Screenshot the last page. Note how long the install took.

## 2. It runs

5. In a browser on that computer, open `http://127.0.0.1:8787/healthz`: it must show
   `"status":"ok"`, `"journal"` and your level. Screenshot.
6. `%APPDATA%\veilgate\` holds `token`, `veilgate.log` and `claude-code-mod\`.
7. Sign out, sign back in. `/healthz` must answer again without anything being started by
   hand.

## 3. Claude Code

8. Open a terminal and start `claude`. Type `/veil`: it must say the private mode is ON and
   the server is running. Screenshot.
9. Type this prompt (fake data): `Écris une note pour rappeler Paul Girard au 06 12 34 56 78
   dans un fichier rappel.txt.` The answer shown to you has the real name; open
   `rappel.txt`: real name and number. Then ask `Répète exactement le nom à rappeler.`: the
   answer shows the name, but the transcript the model saw holds `<PERSON_1>` (check with
   `/veil`: values masked > 0).
10. `/veil off` must be refused ("not allowed by your administrator").
11. Stop the server: `veilgate stop` in a terminal. Type any prompt in Claude Code: it must
    be answered after a wait of about 20 seconds: the add-on starts the server itself.
    Rename `command.json` in your veilgate folder, stop the server again: the prompt must now be refused ("not sent").
    Put the name back, and open **veilgate** from the Start menu.
    Then rename the `claude-code-mod` folder there, as if a Claude update had broken the
    add-on, and restart Claude Code: a prompt must be refused, naming the add-on. Put the
    name back and restart.

## 4. Claude Desktop and Cowork

12. **Only once the administrator settings of [COWORK.md](COWORK.md#what-the-administrator-must-do)
    are in place** (Cowork's own file tools off): without them Cowork reads the folder in
    clear, whatever veilgate does. Restart the Claude desktop app. In Cowork, on the test folder, put a fake contract
    (`contrat-dupuis.txt` holding "Hélène Dupuis, 4 rue des Lilas, 69003 Lyon") and ask:
    "Liste les fichiers du dossier et dis-moi qui est le client." The file name and the
    answer the model works from show labels; nothing in the conversation shows "Dupuis".
    Screenshot.

## 5. The clipboard

13. Copy "Écris à Paul Girard (paul.girard@exemple.fr)." from Notepad, press **Ctrl+Alt+M**,
    paste into Notepad: labels, and a small veilgate window above the clock. Copy
    `Bonjour <PERSON_1>,`, press **Ctrl+Alt+R**, paste: the real name. Screenshot the window.
    Try it once with "Do not disturb" on: the window must still show.
    Click the shield near the clock: the menu opens; **Vérifier l'installation** opens a
    report with no `[fail]` line. Right-click a text file, **Send to** → **veilgate -
    masquer**: a masked copy appears beside it.

## 6. Upgrade, uninstall, silent install

14. Run the installer again over the installed copy (an upgrade). It must not ask to close
    anything by hand, even with Claude Code and the Claude desktop app open, and `/healthz`
    must answer after.
15. **Settings → Apps → veilgate → Uninstall**. After it: no `veilgate` folder under
    `%LOCALAPPDATA%\Programs`, no `claude-code-mod` folder, `/healthz` does not answer,
    `~\.claude\settings.json` no longer names the add-on, `token` and `veilgate.log` are
    gone. Your dictionary and the `settings.json.avant-veilgate` backup stay. Do it with
    the Claude apps open.
16. Silent install from PowerShell:
    `.\veilgate-setup-<version>-windows.exe /VERYSILENT /SUPPRESSMSGBOXES /TASKS="autostart"`,
    then check `/healthz`. Uninstall again.

## 7. Speed on this computer

17. From the repository, if Python is available there:
    `uv run python eval/bench.py --command "%LOCALAPPDATA%\Programs\veilgate\veilgate.exe"`.
    Otherwise note how long `/healthz` takes to answer after sign-in.

## Results

### First run, 1 December 2026

Windows 11 Pro 25H2, an office laptop with 16 GB, standard account, no UAC prompt. Installer
`veilgate-setup-0.1.0-dev-windows.exe`, built by the release workflow.

| Step | Expected | Result | Cause, and what changed since |
|---|---|---|---|
| 1 hash | matches | ✅ | |
| 2 SmartScreen | warning, "Run anyway" works | not seen | The file had no "downloaded from the internet" mark (Firefox download finished by hand). To redo with Edge. |
| 5 healthz | ok | ✅ | |
| 7 after sign-in | ok | ✅ | Prompts are refused while the server is not up, as intended. |
| 8 /veil | ON, running | ✅ | |
| 9 file | real values on disk | ❌ refused | The Claude desktop app also gives its Code sessions the Cowork file tools (`veil_write`), with their own label table; the model used them, and they refused labels from the add-on's table. Changed, not yet verified on Windows: the add-on holds that MCP server back, hides its tools and refuses their calls. |
| 10 /veil off | refused | ⚠️ no answer shown | Not understood yet. To redo. |
| 11 server stopped | prompt refused | ✅ | |
| 12 Cowork | labels only | ❌ "Dupuis" reached the model | Most likely Cowork read the file with its own tools, since the administrator settings were not in place; which tool it called was not noted. veilgate's file tools mask this file (`contrat-<PERSON_1>.txt`, `<PERSON_1>, <ADDRESS_1>`). The installer offered to "protect a folder"; changed: it says the protection needs those settings, and step 12 requires them. |
| 13 clipboard | masked, restored | ⚠️ no notification | Masking and restoring work. To try on that computer: the `PS_NOTIFY` script of `veilgate/__main__.py` run by hand in PowerShell. |
| 14 upgrade | no manual step | ❌ asked to close two `veilgate-server.exe` | `veilgate stop` stops the server, not the `mcp` processes the Claude apps start. Changed, not yet verified: the installer stops every veilgate process of its own folder, and the release workflow upgrades and uninstalls with an `mcp` process running. |
| 15 uninstall | nothing left but the dictionary and backup | ❌ 113 files left | Same cause. Changed, not yet verified: the uninstaller also takes veilgate out of the Claude apps and removes the whole program folder, the token and the logs. |
| 16 silent | ok | ⚠️ 3 `.pyd` left | Probably removed before the server had exited. Same change. |
| 17 speed | | 131 s after sign-in | 118 s of it is Windows delaying programs of the `Run` key; the server is ready 13 s after it starts. Claude Code refuses prompts until then. Open. |

Also seen, open: technical text masked by mistake in a protected session (`ToolSearch`,
`uvicorn`, `False` as names, `127.0.0.1` as an IP address, a log timestamp as a phone
number); refusals not written to `veilgate.log`.

### Second run, 23 December 2026, in a virtual machine

Windows 11 Enterprise LTSC (build 26100, French), 4 virtual processors, 4 GB then 3 GB, standard
account, no Visual C++ runtime, no Claude app. Installer built in that machine from the
working tree (Inno Setup 6.7.3), then marked as downloaded from the internet. Clicks and
keys were sent to the real desktop session, and each result read on screenshots or on disk.

| Step | Expected | Result | Note |
|---|---|---|---|
| Test suite on Windows | passes | ✅ | First run ever on Windows. It found that `C:` was taken for a person in every path, and that spaCy does not load without the Visual C++ runtime. Both fixed. |
| 2 SmartScreen | warning, "Run anyway" works | ✅ | "Unknown publisher", as expected until the installer is signed. |
| 3 install | no admin prompt | ✅ | 75 s at most from **Install** to a server that answers. |
| 5, 6 healthz, folder | ok | ✅ | |
| 7 after sign-in | ok | ✅ 36 s | After a restart: Windows started veilgate 19 s after the session opened, the server was ready 17 s later. The first run measured 131 s on another computer. |
| 8 to 11 Claude Code | | **not run** | Needs a signed-in Claude account. On Linux, the real Claude Code started a stopped server through the add-on. |
| 12 Cowork | | **not run** | Same reason, and needs the administrator settings. |
| 13 clipboard | masked, restored, message seen | ✅ | "Do not disturb" was on. A Windows notification showed nothing there, not even in the notification list, which may be what happened in the first run; veilgate now draws its own window. |
| 13 icon and menu | opens by mouse and keyboard | ✅ after a fix | Keyboard checked before packaging, the rest in the installed copy: "Check the installation" and "new conversation" work. The menu could ask the same question twice; fixed and checked again. |
| 13 `veilgate doctor`, masked file copy | no `[fail]`; labels only | ✅ | The **Send to** shortcut was started with a file from a script, not clicked in Explorer. |
| 14 upgrade, `mcp` process running | no manual step | ✅ | Silent: exit code 0 in 57 s, server back after 73 s. |
| 14 upgrade by hand | choices kept | ⚠️ then fixed | "Start veilgate at login" came unticked. Fixed; with the rebuilt installer it stays ticked and veilgate starts again. |
| Word, Excel, PowerPoint files | labels only | ✅ | One small file of each, `file mask` in the installed copy. |
| Installer pages | readable | ✅ | Every page, in French and in English. |
| 15 uninstall, `mcp` process running | nothing left but the dictionary and backups | ⚠️ then fixed | Program folder, token, logs, add-on and shortcuts gone. The program folder stayed in the user's `Path`. Fixed, then checked with the rebuilt installer: `Path` is back exactly as it was. |
| 16 silent | ok | ✅ | 73 s from the start of the installer to a server that answers; `veilgate doctor` had no warning; silent uninstall. |

### Third run, on a real computer

Steps 8 to 12, with signed-in Claude apps. Also check, in a Claude Code session: `/mcp` lists the veilgate server as held, and no
`veilgate-server.exe mcp` process runs under Claude Code. In Cowork, note which tool reads
the file (`veil_read` or Cowork's own).

| Step | Expected | Result | Screenshot / note |
|---|---|---|---|
| 1 hash | matches | | |
| 2 SmartScreen | warning, "Run anyway" works | | |
| 5 healthz | ok | | |
| 7 after sign-in | ok | | |
| 8 /veil | ON, running | | |
| 9 file | real values on disk | | |
| 10 /veil off | refused | | |
| 11 server stopped | prompt answered; refused without `command.json` | | |
| 12 Cowork | labels only | | |
| 13 clipboard, icon, Send to | masked, restored, message seen | | |
| 14 upgrade | no manual step | | |
| 15 uninstall | nothing left but the dictionary and backup | | |
| 16 silent | ok | | |
| 17 speed | | | |

Whether to sign the installer is decided from step 2's screenshots: how alarming the
warning looks to an employee.

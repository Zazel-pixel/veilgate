# Making veilgate work on Windows: journal, 23 December 2026

What was found, what was tried and what went wrong. The results themselves are in
[WINDOWS-TEST.md](../WINDOWS-TEST.md).

## How it was tested

A throwaway copy of a Windows 11 virtual machine, with a standard account signed in to its
desktop. Tests, the build and the installer ran inside it. Keys were sent from outside the
machine, clicks from a small script in the session, and screenshots were read.

## Found on Windows, never seen on Linux

- **`C:` was a person.** Every path started with `<PERSON_1>:/`. The labels in a listing then
  no longer matched the files. A drive letter is no longer a name, and a shown file name now
  resolves inside its folder even if that folder was masked differently before.
- **spaCy does not load on a clean Windows**: no Visual C++ runtime. The installer and
  `uv sync` now bring it.
- **"Do not disturb" drops notifications without a trace.** Replaced by a window of our own.
- **Accents were lost in pipes and hooks**: Windows reads UTF-8 as its own code page, so
  names were garbled and missed. Everything is read as bytes now.
- **Excel saves CSV in the Windows code page**: a dictionary saved that way did not load.
- **Notepad adds a byte order mark**: settings and policy files with one were refused.
- **Damaged Claude settings** stopped the setup half-way. They are left as they are and named.
- **An upgrade by hand unticked "Start veilgate at login"** (Inno Setup's `checkedonce`), so
  protection would not have come back. The silent upgrade could not show it.
- **The uninstaller left the program folder in the user's `Path`.**
- **Windows holds back programs started at login.** The Claude Code add-on now starts the
  server itself. Prompts are still refused until it answers.

## Added

The icon near the clock with its menu and shortcuts; `veilgate start`, `doctor`, `tray`,
`file mask` and `file unmask`; **Send to** shortcuts; Word, Excel and PowerPoint text in the
Cowork tools; refusals in the log, by kind only.

## Mistakes made on the way

- `veilgate clip` was broken for a while: a local variable had the same name as the function.
  The clipboard tests caught it.
- The first version of the icon's menu ignored the keyboard when opened with Enter. It used
  the old notification protocol; it now asks for version 4.
- The icon asked for `/healthz` every five seconds and filled the log. Those lines are
  dropped.
- The test of a 1.26-million-character text looked hung on Windows. It is slow there (about
  three minutes in the machine), not stuck: it now runs apart from the others.
- PyInstaller collected the test modules of spaCy. They are left out now.

- The icon's menu could open the "new conversation" question twice. Found only by clicking in
  the installed copy, after the work had been called finished.
- The "Yes" button looked dead under the mouse. The test bench's own console window was
  covering it: a plain Windows dialog clicked the same way, without the console, answered.
- The computer ran short of memory with several sessions open, and its memory guard stopped
  the virtual machine in the middle of a test. It was started again with 3 GB.

## Added the same evening: what if a Claude update breaks the add-on?

The question came from the first reader. The answer was bad: Claude Code skips an add-on that
does not load, so prompts would have left in clear with the shield still blue. "Claude Code
loads the add-on" in `veilgate doctor` only meant that the settings named it; the line now
says so.

A settings hook now blocks such prompts. Tried in the real Claude Code on Linux, versions
2.1.332 and 2.1.354, with the API address pointed at a dead port: with the add-on, prompts and
commands go through; with the add-on absent, not parsing, or using an unknown event, they are
blocked. An add-on that throws refuses the prompt itself.

The first version left its mark in `prompt.submit` and wrongly blocked commands that run as a
fork, which never raise that event. The mark is now left in `classic.UserPromptSubmit`, which
Claude Code raises each time it is about to run the hook.

On Windows, the installed copy was tried without Claude Code: the declared command was run by
hand as the standard user. With a mark it lets the prompt through, without one it blocks. It
takes about 0.35 seconds per prompt, 2.3 the first time. Uninstalling takes the hook out of
the settings.

A review then found that unreadable input blocked only through `onFailure`, which older Claude
Code versions do not know. The hook now answers "block" itself. The settings written by
`veilgate setup` were also tried as they are: a prompt goes through, and is refused once the
add-on's folder is renamed. All of this was `claude -p` on Linux. Interactive sessions, the
desktop app and Claude Code on Windows have not been tried with the hook.

## Licence and README

The licence changes from MIT to Apache 2.0, before any release and with a single author. The
frozen builds carried neither veilgate's licence nor those of many packages they include: the
spec now collects them under `licenses/`, and the smoke test checks it. Release
0.1.0 is built with them. The README was rewritten shorter;
the figures it dropped are all in EVIDENCE.md.

A French README and a guide for Claude Code ([INSTALL-WITH-CLAUDE.md](../INSTALL-WITH-CLAUDE.md))
were added. Every command of that guide was run as written in an empty Linux container without
Python: install, `doctor`, blocking hook, update and removal. Nobody has yet had Claude itself
follow it, and it has not been run on Windows or macOS. The diagram said "nothing stored", which
the encrypted label journal had made false; it now says "no external service".

## A server that did not stop

The first build of release 0.1.0 failed: on Windows, `veilgate stop` was accepted and the
process never exited. A connection reset by the other side makes asyncio skip its count of open
connections, and the web server waited for that count without a limit. It now waits 5 seconds at
most. It is intermittent: the same check had passed on the earlier builds.

## Not done

Claude Code and Cowork on Windows with a signed-in account, the Cowork administrator
settings, a computer with several users, code signing.

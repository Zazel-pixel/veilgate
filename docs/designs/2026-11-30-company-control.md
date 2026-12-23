# veilgate as a product a company deploys itself

* **Author:** Zazel
* **Date:** 2026-11-30

## Overview

veilgate replaces French personal data with reversible labels such as `<PERSON_1>` before
text reaches Claude, and puts the real values back where the user needs them. Today it is
a working open-source tool. It runs as a local proxy for the API, a Python library, a
clipboard tool for web chats, a Claude Code mod, and an untested claude.ai extension.

The goal is a product a company installs and runs without its author. It should work on
Windows and macOS laptops with or without admin rights, cover every way employees reach
Claude (chat, Claude Code, Cowork with file access, API), offer configuration levels from
zero-setup to developer, prove its effect with real tests, and ship with an installation
guide and a GitHub page. ChatGPT and Gemini come later, and nothing built now should
block them.

## Analysis

Seven independent reviewers read this concept against the code. None had web access, so
every statement below about Cowork, claude.ai internals, signing, Ollama or datasets is
**unverified**.

### The code breaks the hard constraints in four places

These must be fixed before any packaging work, because packaging would ship them.

1. **A lost session corrupts files silently.** When a session expires (one hour), is
   evicted or the server restarts, the server creates an empty one. Old labels then
   restore to nothing, or worse to a different person: the new `<PERSON_1>` is Marie
   while the conversation's `<PERSON_1>` was Paul. A file edit then writes the wrong
   name. Requirement: refuse any tool call or write that carries a label the session does
   not know, and tag each session with a generation id so a restarted one is detected.
2. **The Claude Code mod sends the system prompt unmasked when masking fails.** It
   relies on an earlier health check, and that check reports "ok" even when the detector
   is broken. Each hook must fail closed on its own, every time.
3. **Restoring every tool argument is an exfiltration channel.** A prompt injection can
   make the model run a shell command or a network call containing `<IBAN_1>`, and the
   mod hands it the real IBAN. Only URLs are protected today. Requirement: restore by
   destination. File writes inside the workspace get real values. Shell, network, MCP and
   web calls keep labels unless a policy allows otherwise.
4. **The local-model tier fails open and caches the weaker result.** When Ollama errors,
   detection silently falls back to rules and the cache keeps that result. A model
   failure must either block or show a visible "reduced protection" state, and never be
   cached.

Three more contradict the documentation: images and documents pass through the mod
unmasked while the docs say binary content is refused. The claude.ai extension sends in
clear without warning when the page changes. The proxy needs a per-use API key, which
conflicts with "no pay-as-you-go".

### One decision shapes everything else: a helper or a control

The concept describes two products.

- **A helper** reduces accidental exposure for employees who want it. Employees install it
  themselves, with no admin rights, and can switch it off.
- **A control** is something the company enforces. It needs a force-installed extension,
  locked settings, `/veil off` disabled, and claude.ai blocked when veilgate is absent.
  That needs device management, which means admin rights on the IT side.

Packaging, the configuration levels and how hard the extension must resist bypass all
depend on this choice. A related choice: does "nothing leaves the workstation" forbid one
company-hosted server? A single server on the company network would remove the
installation problem entirely, using the Docker image that already exists.

### Cowork is the riskiest unknown

Nothing is known yet about what Cowork lets a third party hook: whether it supports
hooks, skills, plugins or MCP. Whether a hook can refuse a file read or rewrite its
content. Whether edits run on the host or in its virtual machine. Whether code in that
machine can reach the host's `127.0.0.1`. Every design for Cowork depends on these
answers.

If no hook exists, one design still works: a **two-view workspace**. Cowork works on a
masked copy of the folder, and a local sync agent writes each change back to the real
files, restoring labels. It costs disk space and can produce merge conflicts, and Office
and PDF files need format-aware masking or must be refused.

### The temporary file of labels: neither option as proposed

The reviewers were unanimous.

- **A plain-text table applied "at the end"** puts every personal value on disk in clear,
  and a crash before "the end" leaves files full of labels.
- **A table kept only in memory** already loses data after an expiry or a restart.

The resolution splits the question in two:

- **Files** receive real values at each write, so there is no "end" step to lose.
- **The table** lives in memory, backed by an encrypted journal per conversation. Its key
  sits in the operating system's per-user key store (DPAPI on Windows, Keychain on macOS.
  neither needs admin). The journal is replayed after a restart. Deleting the
  conversation deletes its key, which makes the journal unreadable.

This protects against other users, backups and a stolen disk. It does not protect
against other programs running as the same user, a limit the threat model already
states.

### Installation without admin rights

- One executable per platform, built with a Python freezing tool, with the spaCy models
  inside (estimated 300 to 600 MB without a local model). It runs per user and starts at
  login with a macOS LaunchAgent or the Windows startup folder. Neither needs admin.
- **Code signing is the likely wall.** Unsigned executables may be blocked by SmartScreen,
  Gatekeeper, or AppLocker/WDAC on locked-down fleets. That may make "no admin" impossible
  in some companies, whatever the code does.
- The browser extension should talk to the server through Chrome's native messaging
  instead of an open local port. That removes the origin allow list and port conflicts.
- An 8B local model is too heavy for a typical CPU-only laptop. A middle tier is more
  realistic: a small named-entity model of a few hundred MB, running in tens of
  milliseconds, or a 1-3B model run only on uncertain passages. Both need measuring.

### Proof that a company would believe

The current numbers overstate the protection most laptops would get:

- **Without the local model** (the likely case), 2.1 to 3.6 % of values leak in full,
  plus 2.8 to 4.6 % partly visible. At 50 prompts a day with three names each, that is
  three to five names a day per employee.
- **With the local model**, the 0 to 0.1 % figure leaves out partial leaks (2.6 to 4.8 %).
  The sets were also no longer blind when it was measured.

Credible proof needs:

- a blind test set written by someone other than the detector's author.
- public French corpora, reported per entity. Candidates include ai4privacy (synthetic),
  WikiNER, MultiCoNER, broadcast transcripts under ELRA licences, and court decisions from
  Judilibre. None has realistic NIR, SIRET or IBAN data, and their licences are unverified.
- tests of restoration accuracy and of multi-turn tool round trips, which nothing
  measures today.
- an attack suite: hidden instructions asking the model to put labels in URLs, encoded
  strings, file paths, shell commands or DNS names. A label split across arguments. A
  planted label used to fish for a value.
- the same "fails closed, round-trips, leaks nothing in captured traffic" tests run
  against every integration.
- latency and memory measured on a reference laptop.

### Configuration in levels

- **Level 0, employee:** nothing to set. A status badge, the number of items masked, and
  a "what does Claude see?" view.
- **Level 1, user:** a preview before sending, where the user can unmask a false positive
  or mask something missed.
- **Level 2, administrator:** a versioned policy file that locks entities, binary
  handling, which tool destinations get real values, retention, and whether users may
  switch protection off.
- **Level 3, developer:** custom recognizers for internal identifiers, the local model,
  the proxy and the library.

When unsure, mask more rather than block. Block only when content cannot be read or
policy forbids it.

### Smaller findings

- The local session API has no authentication. Session names can be guessed, `/veil/mask`
  returns the whole table of values, and on shared Windows servers another user could
  read it. It needs a per-install secret and opaque session handles.
- The label format is copied in three places (Python, the mod, the extension). One
  versioned contract, published by the server, should replace the copies before clients
  are deployed.
- API-specific code sits in the core and should move to an adapter, so ChatGPT and
  Gemini can be added later.
- Restoration always writes the first spelling seen, so a file edit can miss "PAUL
  GIRARD" when the label was learned as "Paul Girard".
- Labels carry no grammatical gender, so Claude may write "relancez-le" about a woman.
- Windows has no clipboard support yet, and notifications are Linux-only.

### Ideal final result

Employees use Claude as they do today and IT configures veilgate once. Claude only reads
labels. Real values appear only at the boundary the user owns: the file on their disk, at
each write, never in a network call or a command. Nothing readable outlives a
conversation except a key the operating system keeps for the user. An unknown label makes
a write fail loudly. It runs per user, on a CPU, without admin, as one executable plus
thin adapters.

Two limits remain whatever is built: detection is never complete, and a description can
identify someone without naming them ("the only female CFO in Lyon").

## Goals vs. Non-Goals

* **In-Scope Goals:**
  * Fix the four fail-open paths and the documentation contradictions.
  * One installable package per platform, per user, for Windows and macOS.
  * Claude Code first, then claude.ai chat (clipboard on all platforms, then a hardened
    extension), then Cowork once its hooks are known.
  * Configuration levels 0 to 3 with an administrator policy file.
  * Blind and public-corpus evaluation, restoration tests, an attack suite, a laptop
    benchmark.
  * Installation guide and GitHub page.
* **Out-of-Scope Non-Goals:**
  * ChatGPT and Gemini adapters (later. The design must not block them).
  * Guaranteeing that nothing is ever missed.
  * Protecting against programs running as the same user.
  * Masking images and scanned documents (refused instead).

## Alternatives Weighed

* **Plain-text table of labels applied at the end of a session:** rejected by all
  reviewers. Personal data on disk in clear, and a crash leaves files full of labels.
* **Table kept only in memory:** rejected. It already loses or swaps values after expiry
  or restart.
* **Encryption key held only in memory:** rejected. A crash makes the journal unreadable.
  the key belongs in the operating system's key store.
* **Restoring real values into every tool call:** rejected. It turns prompt injection
  into exfiltration through shell and network tools.
* **Labels identical across conversations:** rejected. They let anyone link a person
  across sessions.
* **Realistic fake values instead of labels:** rejected as a default. A fake value that
  is not restored looks like real data, so the failure is silent. Kept as an option where
  a format must validate.
* **A system-wide interception of encrypted traffic:** rejected. It needs certificates,
  admin rights, and breaks on pinned connections.
* **Virtual file system drivers for Cowork:** rejected. They probably need admin rights
  or kernel extensions (unverified).
* **The 8B local model as the default tier:** rejected. Too slow and heavy for typical
  laptops. A smaller middle tier is preferred.
* **The browser extension sold as a company control:** rejected unless force-installed
  and able to prove it is active before each send.
* **Blocking every uncertain prompt:** rejected. Employees would switch it off.
* **Building ChatGPT and Gemini adapters now:** rejected for now.
* **Polishing the GitHub page before one surface installs on Windows and macOS:** rejected
  by the simplicity reviewer. The page should describe something installable.

## Key Decisions & Staging for Next Steps

* **Decided by the owner (2026-11-30): veilgate is a company control, not a helper.**
  Employees cannot switch it off unless the administrator allows it; when unsure, it
  refuses. Still open: whether a company-hosted server is acceptable, and the Cowork
  design once its hooks are known.
* **Done after this decision (2026-11-30):**
  * Lost label tables are refused (generation id, 409), never rebuilt in silence; writes
    with unknown labels are refused; sessions now last 24 hours idle.
  * `/healthz` runs a real detection and checks the local model; the mod refuses to send
    when it fails; the system prompt is withheld, never sent in clear, if masking fails.
  * Tool arguments keep labels by default. The proxy restores only tools the
    administrator lists; the mod restores only file writes inside the working directory
    and local reads, and tells the model to use file tools.
  * A local-model failure refuses the request (503) and is not cached.
  * The mod withholds images and documents, and `/veil off` is locked by default.
  * A live run wrote `note.txt` with the real name while the model only saw `<PERSON_6>`.
* **Settled:** files get real values at each write. The label table is in memory with an
  encrypted journal. Tool destinations other than workspace files keep labels by default.
  unknown labels refuse the write.
* **Order of work:**
  1. Decide helper or control, and workstation or company network.
  2. Fix the four fail-open paths, the lost-session corruption and the contradictions.
  3. Run short experiments: Ollama without admin. A frozen build on clean Windows and
     macOS machines. Signing and SmartScreen/Gatekeeper/AppLocker behaviour. Chrome
     distribution. Claude.ai network capture. Cowork hooks and loopback access. Claude
     Code subscription login through a custom base URL.
  4. Build the versioned local API with a per-install secret, the policy file and the
     encrypted journal.
  5. Ship Claude Code first, with the clipboard tool on Windows and macOS for chat.
  6. Run the blind holdout and the attack suite.
  7. Then the hardened extension, Cowork, the configuration levels, and the GitHub page.

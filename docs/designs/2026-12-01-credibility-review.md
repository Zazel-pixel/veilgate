# veilgate: reliable and credible for a startup

* **Author:** Zazel
* **Date:** 2026-12-01
* **Previous round:** [2026-11-30-company-control.md](2026-11-30-company-control.md)

## Overview

The owner wants veilgate to be something a startup, an employee or a manager can rely on.
Today it "looks lightweight": not enough proof, configuration, certainty or measured
efficiency. Success is when no real defect remains and the owner would want to use it in
their own company. The proposed work: strong reproducible proof, a real install test on a
real Windows machine, a single "filter intensity" setting for
non-experts with a lockable advanced configuration, and ChatGPT and Gemini support on as
many surfaces as possible, each ranked by how strong a guarantee veilgate gives.

## Analysis

Seven independent reviewers read the concept against the code. None had web access:
everything about OpenAI, Google, their apps and command-line tools, code signing,
SmartScreen and datasets is **unverified**.

### Why it looks lightweight

All seven agree. The feeling comes less from missing features than from four things:

1. **Claims the code does not back.** The "company control" reads every setting from the
   employee's own environment. An employee can set `VEILGATE_ALLOW_OFF=1`, point the
   add-on at a fake server that always answers "healthy", restart the server with weaker
   settings, or run `veilgate setup --remove`. No administrator lock exists.
2. **Headline numbers the project's own history contradicts.** The README shows 2.1 % for
   the second test set, but the history file calls the first look, 4.0 %, the honest
   figure. Each test set has only 10 sentence shapes. False masks are counted on 10 clean
   prompts. The second set has no social security or SIRET numbers at all, yet the README
   lists those types. The evaluation does not even run the settings that ship.
3. **Documents that contradict each other** on what a buyer checks first: how long sessions
   last (one hour in one guide, 24 hours in the code), what happens when the local model
   fails (one guide says the rules keep working, the code refuses), whether Cowork was
   tested (both, on the same page). Two links are broken. The configuration page omits two
   security settings.
4. **Proof that only the author has produced.** Every test set was written by the person
   who wrote the detector.

### The fixes that matter, in order

**Make the control real.** One policy file at a machine-wide location the employee cannot
write to. Its locked settings beat environment variables, and one loader serves every entry
point, the Claude Code add-on included. A `veilgate config explain` command shows each
value and where it came from. `/healthz` reports the version, the level and a fingerprint of
the effective settings, and clients refuse a server whose settings do not match the policy
(today a server with names switched off still reports "ok"). The limit must be said openly:
without device management, a per-user install protects against accidents, not against a
determined employee.

**Make the numbers honest.** Two tables, never mixed: first-look figures on sets the code
had never seen, frozen forever, and regression figures refreshed by CI. Every number shows
its sample size and a 95 % confidence interval. One "exposed" figure combines full and
partial leaks. A manager-level figure: the share of prompts with at least one leak, and
what that means per employee per day. The evaluation runs through the same settings code
as the product.

**One consistency pass over the documents,** with CI checks that compare documented
defaults to the code, catch broken links, and fill numbers in from results files instead
of typing them.

**Proof a small project can afford:**

1. A blind test set written by someone else, sealed before the code is frozen: only its
   fingerprint is committed, it is measured once, then it becomes a development set. About
   300 documents, with enough values of each type to bound the rate (zero leaks out of n
   only shows the rate is below about 3/n). Two sets are needed over time, since each one
   is used up after one look. A paralegal, an HR contact or a freelancer is better than a
   model from another vendor. This has the longest lead time, so it starts first. Paying
   someone needs the owner's approval.
2. **Presidio alone** as a row in every table. It is already a dependency, so this costs
   one configuration. It shows what veilgate adds.
3. **An attack suite.** In CI, with no model: a scripted fake upstream returns tool calls
   that try to carry labels out through URLs, base64, file paths, shell commands, DNS names,
   labels split across arguments or stream chunks, and a planted label. It runs against the
   proxy and the Claude Code add-on. It counts exfiltration successes per surface. The known
   gap, a script written to a file and then run, is published as an expected failure.
4. **Restoration and multi-turn tests,** which nothing measures today.
5. **Speed and memory** on the packaged build: cold start, delay at 200, 2,000 and 20,000
   characters, memory at rest and at peak, with and without the local model. The Windows CI
   runner gives free numbers, labelled as a virtual machine. A real machine gives
   real ones.
6. Public corpora later, for names only, once their licences are checked.

Each claim lives in one machine-readable file (`evidence/claims.yaml`) from which CI
generates the proof page: the claim, its scope, who produced the evidence, sample size,
the command to reproduce it, and the date of the last run. A claim not re-run for the
current release is marked stale.

**The real Windows install,** on a standard account, downloaded through the browser as an
employee would: screenshots of every warning, sign out and in, server running without a
window, Cowork wiring, a canary that must not leak, server killed and a prompt refused,
upgrade over a running server (the installer does not stop it today, so files will be
locked), uninstall, silent install. Two gaps to close first: the installer does not ship
the Claude Code add-on at all, and CI never runs the installer itself, only the program
before packaging. On Windows the server probably writes its log nowhere. The signing
decision follows the screenshots. Until then, published file hashes and build provenance
cost nothing.

**Label tables survive a reboot.** Today every reboot or update breaks open conversations.
It is safe, but an employee sees it daily and reads it as unreliable. The encrypted journal
settled in the previous round is not built yet.

**Show that it works, week by week.** Counts-only events for every call and refusal, a
local counter, and a weekly receipt: "1,240 values masked, 3 sends refused, 0 unknown
labels written".

### The intensity setting

What actually moves the leak rate today is not what a dial would suggest. The
sentence-start setting gives the same rate in all three positions. The small language model
leaks more for the same delay. Only three things matter: the client list (2.1 to 0.4 % at
no cost in speed), the local model (about 0 %, about a hundred times slower, needs a
capable machine), and the model size.

Three words already compete for "level": who may change what, how hard the control is, and
the new intensity. The reviewers propose three separate axes:

1. **Authority:** defaults, then administrator policy, then user preferences. A locked
   setting cannot be changed lower down.
2. **Detection intensity:** one preset that sets entities, threshold, model, local-model
   use and whether a client list is required. The administrator sets a floor and users can
   only go higher.
3. **Enforcement:** refusing unreadable content, tool arguments keeping labels, refusing
   unknown labels, blocking when unhealthy. **Intensity never lowers this.**

Each level is named by what it does and costs ("standard", "standard with client list",
"with local model") and shows its measured leak rate, false masks and delay, or "not
measured". The middle level must reproduce today's defaults exactly, so the published
figures stay true. A level a machine cannot run is refused visibly, never quietly lowered.
One reviewer would skip the dial altogether: one safe default plus two switches (client
list, local model) next to their cost. The two views meet if the dial is simply a preset
in the policy file.

### ChatGPT and Gemini

Adding them now reverses a recorded decision and goes against the owner's own test for
success, since each surface adds places for defects. Five of seven reviewers would defer
or cut it hard. If it goes ahead:

- **First, split the Anthropic-specific code into an adapter.** The detector, the label
  table, the restorer, the sessions and the dictionaries are already neutral. The request
  validation, the walk through the request, the stream rewriting and the routes are
  Anthropic-only. Each new API needs its own adapter: moderate work, and every change in a
  vendor's API becomes maintenance under the "refuse unknown fields" rule.
- **A conformance kit every surface must pass** before it is called supported: refuses when
  veilgate fails, restores correctly, nothing real in the captured traffic. A versioned
  label format served by `/healthz`, since the pattern is copied in three places.
- **Guarantee classes, the same for every vendor:** enforced (no unmasked path once the
  administrator's settings and outbound blocking are in place), refuses on failure (but
  another path exists), best effort (depends on an interface that is not public), with the
  user's help (clipboard), none.
- **Ranked surfaces, all unverified:** the APIs through the proxy (strongest), the Python
  library (already neutral), the Codex and Gemini command-line tools if their hooks can
  rewrite prompts (needs a probe like the Cowork one), MCP file tools where local MCP
  servers are accepted, the clipboard (needs Windows support first), web extensions (a
  maintenance trap, never a control).
- **The cheapest step:** clipboard support on Windows and macOS. It covers chatgpt.com and
  gemini.google.com as a helper, with no adapter. Then an OpenAI-format proxy adapter.
- Nothing about ChatGPT or Gemini goes on the README until each surface has its evidence.

### Smaller findings

- The working directory is never masked, so a path such as `Clients/Hélène Dupuis/` goes
  out in clear in the system prompt.
- The demo page is on by default and would spend an API key found in the environment.
- The CI gate allows 5 % leaked while the worst set is at 3.8 %.
- Words for non-experts: say what "2.1 % leaked" is a share of, define "partly visible",
  call the mod a "Claude Code add-on", explain why the test documents are synthetic, add
  that a data-processing agreement with the AI provider is still needed.
- The Cowork guide tells employees to protect a folder, but protection only exists once the
  administrator turns off Cowork's own file tools. The status should say so.

### Ideal final result

A manager reads one page listing each surface with its guarantee class and who could
bypass it. Each level shows a leak rate measured on unseen text, with its interval, next to
Presidio alone. An attack report shows no tool call got a real value out. The installer is
signed or verifiable by hash, installs per user, survives a reboot without breaking
conversations, and takes its settings from a policy the employee cannot change, visible
through `/healthz`. Every number is reproduced by one command and no document contradicts
another. Other assistants use the same core and pass the same kit, added when someone needs
them. "No real defect" is measured by a dated defect log and a few weeks of use in a
company without a blocker.

## Goals vs. Non-Goals

* **In-Scope Goals:**
  * A policy file the employee cannot override, one settings loader, `config explain`,
    and a `/healthz` fingerprint checked by clients.
  * Honest numbers: first-look and regression tables, sample sizes, intervals, exposed
    rate, prompts-with-a-leak rate. The evaluation run through the shipping settings.
  * A documentation consistency pass with CI checks.
  * A blind set written by someone else, Presidio as a baseline row, a deterministic attack
    suite, restoration tests, speed and memory measurements. A generated proof page.
  * A real Windows install test, the installer run in CI, the Claude Code add-on shipped by
    the installer, a log file on every system. Signing decided from evidence.
  * Label tables that survive a reboot.
  * Counts-only events and a weekly receipt.
  * Intensity presets on the detection axis only, each with measured costs.
  * Guarantee classes and a conformance kit, before any new vendor.
* **Out-of-Scope Non-Goals:**
  * A dial that can weaken enforcement.
  * Web extensions presented as a control.
  * Sending detection to a cloud service.
  * Public corpora before their licences are checked.
  * Listing ChatGPT or Gemini as supported before their evidence exists.

## Alternatives Weighed

* **A cosmetic slider over settings that do not move the leak rate:** rejected by the
  reviewers. The sentence-start setting changes nothing measurable.
* **An intensity level able to lower enforcement:** rejected. Enforcement is a separate
  axis.
* **Configuring a control through user environment variables:** rejected. It is what makes
  the control bypassable today.
* **Publishing 0.0 % or 2.1 % without the first look, the sample size and partial leaks:**
  rejected. A careful buyer finds the contradiction in the project's own history.
* **ChatGPT and Gemini web extensions as a control:** rejected. They depend on page
  structure and are not enforced unless force-installed.
* **Many vendors before the adapter split and the conformance kit:** rejected. Each
  surface would bring its own unproven defects.
* **Five proof projects at once:** rejected. The blind set, the Presidio row and the
  attack suite come first.
* **Polishing the README before the real install:** rejected by the simplicity reviewer.

## Key Decisions & Staging for Next Steps

* **Decisions for the owner:**
  * D1: where the policy file lives and what it can lock.
  * D2: ChatGPT and Gemini now (reversing the previous decision) or after the conformance
    kit. And if now, start with clipboard on Windows and macOS.
  * D3: the reference laptop, and the leak budget accepted for each level.
  * D4: who writes the blind set, and whether they are paid.
  * D5: how the Claude Code add-on is distributed (installer, marketplace, both).
* **Order of work proposed by the reviewers:**
  1. Cheap credibility fixes: documents, CI checks, honest README figures, the installer
     run in CI.
  2. The owner's decisions above.
  3. Start the blind-set writer in parallel.
  4. The real Windows install, then macOS, then signing.
  5. Policy file, per-install secret, encrypted journal, `/healthz` fingerprint.
  6. Evaluation through the shipping settings, Presidio row, attack suite, restoration
     tests, speed bench.
  7. Intensity presets, measured with step 6's tools.
  8. Adapter split, label contract, conformance kit. Then, if decided, the clipboard on
     Windows and macOS, an OpenAI-format proxy adapter, Gemini, probes of the command-line
     tools. The Chrome extension stays frozen and labelled experimental.

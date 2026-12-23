# What works, what does not, what is untested

State of veilgate 0.1.0 on 23 December 2026. Each figure here is checked against its
measurement by `tools/gen_evidence.py --check`. Sample sizes, sources and the commands to
reproduce them are in [EVIDENCE.md](EVIDENCE.md).

## In one paragraph

veilgate masks most personal data, not all of it. On French office documents written by
someone who never saw the code, the default level let 7.3 %<!-- claim:first-look-sealed2 -->
of values through whole, and 14.0 %<!-- claim:first-look-docs-sealed2 --> of documents kept at
least one value in clear. Nearly every value that gets through is a person's name. Emails,
phone numbers, IBANs, social security and SIRET numbers were all caught. In Claude Code, with
the Claude API and for files in Cowork, masking and restoring work in live tests on Linux. On
Windows, the installer, the icon and the clipboard shortcuts work in a virtual machine; Claude
Code and Cowork there, the browser extension, and the OpenAI and Gemini APIs have not been
proven yet.

## Detection

Measured on sealed set 2: 300 documents, 794 values, written by an agent from a brief after
the last round of fixes, measured once.

| Level | Values leaked whole | Cost |
|---|---|---|
| Presidio alone, for comparison | 37.8 %<!-- claim:leak-presidio-sealed2 --> | |
| `standard` (default) | 7.3 %<!-- claim:first-look-sealed2 --> | a few milliseconds per document (median 4 to 12 ms across runs on one desktop) |
| `standard+list`, half the names in a client list | 3.0 %<!-- claim:leak-list-sealed2 --> | a client list to maintain |
| `thorough`, local model qwen3:8b | 3.1 %<!-- claim:leak-thorough-sealed2 --> | about 0.5 s per document, with Ollama on a machine with a GPU |

**What gets through:** names typed in lowercase in chats, names in form fields, some Slavic
and African names inside sentences.

**Where it does worse:** short sentences full of foreign names and foreign phone and street
formats. On a public corpus of that kind, `standard` let 18.1 %<!-- claim:leak-standard-public -->
through, `thorough` 5.9 %<!-- claim:leak-thorough-public -->. Those two figures are not blind:
round 3 worked on that corpus.

**False masks:** a few ordinary words taken for names, such as "Bonjour Maître" or "Phénix".
They make an answer less readable but expose nothing.

## Where veilgate is used

| Through | Works | Not working or not tested |
|---|---|---|
| Claude Code, with the add-on | ✅ Live test on Linux: the model answered with a label, the file it wrote held the real name and phone number. If a Claude update stops the add-on, prompts are blocked (simulated on Linux) | The check that blocks prompts when the add-on does not load has not been run by Claude Code on Windows. Windows: the first run failed (file write refused). Changed, not yet verified: it needs a signed-in Claude Code on Windows |
| Claude Cowork, files | ✅ Live test on Linux: Claude saw only labels, the file it wrote held the real name | Needs four administrator settings, not tested in Cowork yet. On Windows without them, a name reached the model, most likely through Cowork's own file tools (which tool was not noted) |
| Claude Cowork, typed messages | ❌ Not masked. Cowork runs no plugin code that could see them, and its hooks did not run in a live test | Waiting on Anthropic ([request](anthropic-request.md)) |
| Claude API, through the proxy | ✅ 4 live calls: plain and streamed answers and tool calls restored | |
| OpenAI-format and Gemini APIs | ✅ The same automated checks as the Claude API pass, against a fake provider | Never called against the real APIs |
| Web chats, clipboard shortcuts | ✅ Tested on Linux, and on Windows 11 in a virtual machine with the real keys | macOS not tried on a real machine |
| Windows installer | ✅ Install, sign-in, upgrade and uninstall without admin rights, in a virtual machine | Not signed: SmartScreen warns |
| claude.ai, Chrome extension | ✅ On a test page: masked before sending, restored on screen, nothing sent if the server is down | claude.ai itself never tried. The test reached the server through a relay, so a real extension worker calling veilgate is untested. Long pastes become attachments and are expected to go out unmasked |

## Security checks

- 60 exfiltration attempts through tool calls (10 routes, 3 API formats, plain and
  streamed): none got a real value out. One known gap is marked as an expected failure in
  `tests/test_attacks.py`: a script that Claude writes and then runs.
- The session API refuses callers without the token file and browser origins it does not
  know.

## By design, not a bug

- **It does not anonymize.** Labels can be reversed on the user's computer, so under the
  GDPR the data stays personal. veilgate lowers exposure. It does not replace a legal basis
  or a data-processing agreement.
- **It withholds what it cannot read.** Images and PDF files are not sent. The text of Word, Excel
  and PowerPoint files is, masked, through the Cowork file tools and the file commands; their
  pictures are not. The proxy and the Claude Code add-on still withhold attached documents.
- **A description can still identify someone** without naming them.

## Still to do before calling it finished

1. Claude Code and Cowork on Windows, with signed-in accounts
   ([WINDOWS-TEST.md](WINDOWS-TEST.md#third-run-on-a-real-computer)).
2. The Cowork administrator settings, tested on a managed install.
3. The browser extension on claude.ai itself, including a long paste.
4. A few real calls to the OpenAI and Gemini APIs.
5. Signed installers. Windows and macOS warn on first launch until then.

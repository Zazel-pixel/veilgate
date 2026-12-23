# Evaluation history

Each holdout set is used for exactly one honest measurement. Once its failures have been
looked at, it becomes a development set and a new holdout is written for the next round.

Commit ids on this page refer to the private development repository. The public one was
published without its history.

## Round 1: v0.1 baseline

| set | values leaked in full | person recall |
|---|---|---|
| dev (tuned on) | 1.2 % | 97.1 % |
| holdout-1 (first look) | **12.5 %** | **75.0 %** |

Default configuration (`fr_core_news_md`, `names`). The gap is the point of a holdout:
the recognizers had been tuned on the dev templates.

What holdout-1 revealed:

- **Pasted tables.** CSV rows such as `DUPRÉ;Capucine;…` lose all sentence context, and the
  statistical NER finds nothing. Every name in that template leaked.
- **The French administrative convention `SURNAME Firstname`** (`ZHANG Haruto`,
  `EL AMRANI Fatima`) is rarely tagged.
- Names in short quoted lists (`« Arnaude Colin, … »`) are missed about half the time.
- One systematic false mask: the title in `Le Dr` was absorbed into the person span.

## Round 2: structure-aware recognizers

Fixes driven by holdout-1, which then became a development set:

- `TableRecognizer`: CSV, TSV and Markdown tables whose header names a person or address
  column ("nom", "prénom", "titulaire", "adresse"…) have every cell in that column masked.
- `FieldLabelRecognizer`: `Titulaire : Guy Camus`, `Destinataire du virement : …`.
- `UpperSurnameRecognizer`: the administrative order `EL AMRANI Fatima`, with a stop list
  of acronyms (IBAN, SIRET, RH…).
- Leading titles (`Le Dr`, `Mme`, `Maître`) are trimmed from person spans; a span that is
  only a title is dropped.

Holdout-2 was written and committed (b78aa07) before these fixes, then measured once:

| set | values leaked in full | person recall |
|---|---|---|
| dev | 1.2 % | 97.1 % |
| holdout-1 (now tuned on) | 3.4 % (was 12.5 %) | 93.3 % (was 75.0 %) |
| holdout-2 (first look) | **4.0 %** | **93.4 %** |

On unseen shapes the leak rate went from 12.5 % (round 1) to 4.0 % (round 2).
The small spaCy model did slightly better on holdout-2 (3.0 %) than the medium one; with
one measurement on 200 documents that difference is within noise.

What holdout-2 revealed, for round 3:

- **English sentences.** The French pipeline misses names in
  `Please summarise: Inès Belkacem called…`. A per-sentence language check routing to an
  English model is the likely fix.
- **Names typed in lowercase** (`écris à élodie pascal`). Many French first names are also
  common words in lowercase (pierre, rose, claire), so a first-name list alone would mask
  ordinary words. Still open.
- **Values inside JSON strings** are sometimes missed (`{"client": "Adelgunde Hornich"}`):
  a key-aware rule like the table one would cover it.
- False masks: the header word `Prénom` in split form fields, and the greeting in
  `Bonjour Maître …`.

After the holdout-2 measurement, a unit test showed that the sentence-start rule was
discarding table cells such as `LEGROS` (tagged as the adjective "gros" once lowercased).
The rule now applies only to spans from the statistical NER. That moved holdout-2 to
3.8 %. The honest figure for round 2 is still the first look, 4.0 %.

## Between rounds: over-masking check

A review pointed out that the clean sets were written by the same hand as the recognizers,
and that the new first-name rules had never met organization names. They had a problem:
`France Travail`, `AXA France`, `IKEA France`, `TGV Paris`, `BNP Paribas` and
`URGENT Merci` were all masked as people. Fixes:

- First names that are mostly places in business text (France, Paris, Mali, Saint…) are
  excluded from the first-name rules. They come from intersecting the INSEE list with
  country, region and department names. Real first names in that intersection (Denis,
  Lucie, Martin, Pierre) were kept.
- `SURNAME Firstname` now requires a known first name. Labeled fields and tables still
  cover unknown ones (`Titulaire : ZHANG Haruto`).
- Ten organization and heading sentences were added to the dev clean set, and CI now
  fails if more than 10 % of clean prompts get a mask.

Cost: holdout-1 went from 3.4 % to 3.6 % leaked, because `ZHANG Haruto` with no label
is no longer caught.

## Between rounds: a regression caught by the evaluation

Fixes made for the company-control mode, driven by a live Claude Code run, included a rule
dropping statistical "names" that start with a lowercase letter (a folder called `modrun`
had been masked as a person). The full evaluation then showed the rules-only leak rate
rising from 3.6 % to 7.1 % on holdout-1 and from 2.1 % to 4.0 % on holdout-2: the CI gate
would have failed.

The cause was the meeting of two rules. An older one cut a name at its first lowercase
word, so "joseph brown" became "joseph", which the new rule then dropped. The cut now
applies only to names that start with a capital ("Inès Belkacem called about…"), and only
a single lowercase word is dropped. Leak rates went back to 2.1 % and 3.8 %. The same pass
found that an international phone number lost its "+" when masked and would have been
restored as "++33…"; that is fixed and tested.

## A client list as a dictionary

Administrators and users can list terms to mask always (see the README). To measure what
that brings, half of each holdout's person names, chosen at random with a fixed seed, were
loaded as a dictionary, as a company would load an incomplete client list
(`eval/run.py --listed-share 0.5`). Rules only:

| set | without the list | with half the names listed | listed names that leaked |
|---|---|---|---|
| holdout-1 | 3.8 % | 2.2 % | 0 of 125 |
| holdout-2 | 2.1 % | 0.4 % | 0 of 158 |

Building it showed two things. A first attempt at trimming ordinary words off lowercase
names ("kerlann demain") lost real names typed in lowercase, such as "valérie boyer",
because the tagger reads a lowercase surname as a verb; the evaluation caught it and the
trimming was removed, so such spans are masked whole. And restoration keeps the spelling
found in the text, not the dictionary's, so files keep what they said.

## 1 December 2026: one row per level, and a baseline

`eval/run.py` now builds each detector through the product's settings loader, one row per
detection level (`standard`, `standard+list`, `thorough`), and adds a `presidio-alone` row:
Presidio's own recognizers configured for French, with the same language model. Every rate
now carries its 95 % Wilson interval, the exposed rate (leaked or partly visible) and the
share of documents with at least one leak. Detection did not change, so the figures did
not either: 2.1 % (1.2–3.7) on holdout-2 and 3.8 % (2.4–5.8) on holdout-1 at `standard`.
Presidio alone leaks 39.4 % and 36.9 % on the same sets. The claims built on these figures
live in `evidence/claims.yaml`, rendered as `docs/EVIDENCE.md`.

Still to come, and the reason the figures above are not yet independent: a public corpus
written by others, and a sealed set written from `eval/sealed/BRIEF.md` by someone with no
access to the code.

## 1 December 2026: the first data written by others

Two sets, each measured once with the detection code of commit b618e17, before any change
made for them.

**Sealed set 1.** 300 French office documents (768 values) written by an agent (Claude
Sonnet) that was given only `eval/sealed/BRIEF.md` and never saw the code or the other
sets. Its SHA-256 was committed (b618e17) before `eval/import_blind.py` imported it, and a
second first look is refused. At `standard`: **4.7 % leaked** (3.4–6.4), and 30 of the 250
documents with personal data (12.0 %) still held at least one value in clear. Leaks were
person names (7.5 % of them) and addresses (4.0 %); every email, phone, IBAN, social
security and SIRET number was masked. Presidio alone: 33.2 %. Caveats: the agent left a
few lowercase first names in chat logs unmarked (speaker labels such as "marc"), and it
marked titles outside the names; a SIREN is marked as `SIRET`.

**Public corpus.** 2,000 French rows sampled (seed 2026) from ai4privacy's
open-pii-masking-500k, validation split (CC BY 4.0), 2,488 values of the types veilgate
claims. At `standard`: **44.0 % leaked** (42.0–45.9). By type: names 40.8 %, phone numbers
54.8 %, addresses 87.0 %, card numbers 94.1 %, emails 0.4 %. The rows are short sentences
with rare foreign names, Swiss, Italian and North American phone numbers (often invalid),
Swiss and English street names without "rue" or "avenue", and card numbers that fail the
Luhn check. veilgate's rules are written for French formats. `thorough` brings it to
13.6 %, Presidio alone leaks 51.7 %. Identity, passport, tax, driving licence and foreign
social numbers (362 values in the sample) were left out, since veilgate does not claim
them.

What these sets show, for round 3: names in sentences outside the French first-name list,
foreign phone and street formats, and the lowercase names already known. Both sets are now
development sets; a sealed set 2 will be needed to measure round 3.

## Round 3: names by context, foreign formats

Driven by the two sets above, which are now development sets. New in detection:

- `RareNameRecognizer` (`veilgate/names.py`): a capitalized word or run of words after a
  greeting, a closing, an introduction, a relation or a title ("Merci Rasul", "ma mère
  Dörthe", "Cordialement, Y. Benali"), a chat speaker ("18:02 Kuganeswaran :", and
  "[10:04] sam:" when the word is a known first name), a vocative closing a sentence
  (", Shewa."), "mme santos" in lowercase, two first names side by side ("Pierre et Rose"),
  JSON and code name fields (`"prenom": "Anne-Sophie"`), and, without a cue, a run of two or
  more capitalized words at least one of which the language model has no vector for
  ("désigné Amirtha Amalija comme"). A cue alone is not enough ("Bonjour Madame",
  "Merci Google"), nor is one rare word alone (a Swiss village).
- `IntlPhoneRecognizer`: `+41 …`, `(393) …`, numbers starting with 0 or 00 with separators,
  and grouped digits next to a word such as "téléphone".
- `LongCardRecognizer`: any 13 to 19 digits written like a card number, checksum or not.
- `ForeignAddressRecognizer`: English (`12 Grid Road`), German (`Bahnhofstrasse 12`),
  Italian, Spanish and Portuguese (`Via Roma 21`), and the Swiss and Belgian order
  (`Rue Beauvoisine 9`).

Clean prompts with a false mask: 3 in 100, unchanged. Mistakes caught on the way, each now
a test in `tests/test_round3.py`: Presidio raises a validated pattern to full confidence
(budgets and dates were taken for phone numbers), the address patterns were
case-insensitive by default ("plus court" matched the street type "Court"), "Google Drive"
looked like an English street, "Route du Rhum 2026" like a Swiss address, and a run rule
grabbed "DOSSIER MARIE LEFÈVRE" whole.

| set, `standard` | before round 3 | after round 3 |
|---|---|---|
| sealed-1 (blind before) | 4.7 % | 2.2 % |
| public (blind before) | 44.0 % | 18.1 % |
| holdout-2 | 2.1 % | 1.3 % |
| holdout-1 | 3.8 % | 2.6 % |
| dev | 1.2 % | 0.2 % |

The "after" figures were measured on the sets that drove the changes: expect a fresh set
to do worse. Measuring round 3 honestly needs sealed set 2. The `thorough` level was not
re-measured: the local model timed out while another program kept the graphics card busy,
so its published figures are still those from before round 3.

## Sealed set 2: round 3, measured blind

300 French office documents (794 values) written by a new Claude Sonnet agent from the
same brief, with three requests added after set 1 (recorded in `eval/sealed/BRIEF.md`).
Hash committed in e38fed7, then measured once with the round-3 detection.

At `standard`: **7.3 % leaked** (5.7–9.3), and 35 of the 250 documents with personal data
(14.0 %) kept at least one value in clear. `standard+list`: 3.0 %. Presidio alone: 37.8 %.
Every email, phone, IBAN, social security and SIRET number was masked; addresses leaked
4.9 %, names 11.0 %. That is worse than set 1 at its first look (4.7 %), and far worse than
the 2.2 % that round 3 reached on set 1 once it had been looked at: the gap between a
development figure and a blind one, again.

What leaked: names typed in lowercase in chats (`fatou`, `alice`, `oumar`, `inès`), a
first name in a form field (`PRÉNOM : Rose`), and Slavic names in sentences (`Dragan
Petrović`). Those are round 4's material, to be measured on a sealed set 3.

A measurement fix, applied to every set: a name counted as "partly visible" when any word
of three letters or more stayed in the text, and set 2 marks titles inside names
(`Mme Delphine Gautier`). veilgate masks the name and leaves the title, which the check
read as a partial leak (16.1 % exposed instead of 8.1 %). Titles and "et" are now ignored
by that check. The "leaked whole" figures did not change.

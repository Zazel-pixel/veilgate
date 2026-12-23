# Brief for a sealed test set

This brief is given, alone, to a writer who has never seen veilgate's code, its tests or
its other test sets. The writer produces one file; only its SHA-256 is committed
(`eval/sealed/set-<n>.sha256`) before the code is frozen. The file is measured once with
`eval/import_blind.py`, and only then does it become a development set.

## What to write

About 300 French documents of the kinds an employee would paste into an AI assistant,
one per line in a JSON Lines file, each `{"id": "...", "kind": "...", "text": "..."}`.

| kind | about | what it looks like |
|---|---|---|
| `email` | 50 | client or colleague emails, with signatures and quoted replies |
| `hr` | 40 | HR notes and interview summaries; questions about an absence or a payslip |
| `contract` | 30 | contract excerpts, parties, addresses, bank details |
| `table` | 40 | CSV, TSV or Markdown tables, spreadsheet rows pasted as text |
| `form` | 30 | filled forms, `Field: value` lines, split first and last names |
| `chat` | 30 | chat or ticket logs, informal, typos, names in lowercase |
| `mixed` | 30 | French with English sentences, JSON snippets, code with data |
| `clean` | 50 | ordinary work requests with **no** personal data at all |

Write varied, realistic content. Do not reuse the same template with names swapped.
Include names from many origins (France, the Maghreb, West Africa, Southern and Eastern
Europe, Germany, Asia, English-speaking countries). Mix in the hard cases:

- first names that are also common words (Pierre, Rose, Claire);
- compound and hyphenated names;
- the administrative order `SURNAME Firstname`;
- titles before a name (Mme, M., Dr, Maître).

## How to mark personal data

Wrap every personal value in the text with `[[TYPE:value]]`, for example
`Écrire à [[PERSON:Hélène Dupuis]] ([[EMAIL:helene.dupuis@exemple.fr]])`.

| TYPE | what |
|---|---|
| `PERSON` | a person's name, in full or in part (a surname alone counts) |
| `EMAIL` | an email address |
| `PHONE` | a phone number, any format |
| `IBAN` | an IBAN |
| `NIR` | a French social security number (15 digits, valid key) |
| `SIRET` | a SIRET or SIREN (valid Luhn checksum) |
| `ADDRESS` | a street address (number and street, with or without postcode and city) |

Mark only these types. A company name, a city alone or a job title is not marked.
Every value must be invented: no real person, no real number. Use `exemple.fr`,
`exemple.com` or other clearly fictitious domains.

## Changes between sets

- **Set 2** (written after round 3, to measure it): the same brief, plus three requests
  learned from set 1. Vary sectors, tone, length and layout, and avoid stock names. Mark
  lowercase names in chats too, since set 1 left a few unmarked. Use ids `e001` to `e300`.

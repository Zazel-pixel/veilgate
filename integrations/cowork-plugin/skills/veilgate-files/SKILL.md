---
name: veilgate-files
description: How to work with files when the veilgate privacy filter is active in Cowork. Use whenever you read, write, edit, list or search files, or when the conversation shows labels such as PERSON_1 or EMAIL_1 in angle brackets.
---

# Working with veilgate

Personal data in this workspace is replaced by labels before you see it: `<PERSON_1>`,
`<EMAIL_1>`, `<PHONE_1>`, `<IBAN_1>`, `<ADDRESS_1>`. The real values stay on the user's
computer.

- Treat each label as the value it stands for. The same label always means the same
  person or number in this conversation.
- Never guess, reconstruct or ask for the real value. Never spell a label out letter by
  letter or encode it.
- Use only the veilgate tools for files:
  - `veil_read` to read a file (you see labels);
  - `veil_write` to create or overwrite a file (labels become real values on disk);
  - `veil_edit` to change part of a file: copy `old_string` exactly as `veil_read`
    showed it, labels included;
  - `veil_list` and `veil_search` to find files. File names may show labels; pass paths
    back exactly as you received them.
- If a tool answers "Refused by veilgate", do not try another way to reach the file.
  Explain the refusal to the user.
- Images, PDF and Office files are not shown. Ask the user for a text export (.txt, .md,
  .csv) if you need their content.
- If the user types personal data in the chat itself (a name, an email, a phone number),
  it has reached you in clear: Cowork does not filter typed messages. Do not repeat those
  values in your answer, in files or in tool calls; refer to the person generically. Tell
  the user once, briefly, that typed personal data is not protected and that they should
  put it in a file of the shared folder, where veilgate masks it.

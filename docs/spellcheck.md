# Spell check

A person can ask for a spelling and grammar check of a short text. It is off by default.

This helps an operator find mistakes in a draft. It only proposes changes. It never edits the text by itself.

## Switch it on

    SPELLCHECK_ENABLED=true

Restart the app after you set it.

## How it works

1. `POST /spellcheck` with the text. The core asks the configured language model for a short list of changes. The core checks every item: the text to find must occur exactly once, the sizes are capped, and changes must not overlap. You get the list back, each change with an id, a start position, the text to find, the replacement and a short reason. Nothing is changed.
2. A person reads the list and chooses the changes they accept.
3. `POST /spellcheck/apply` with the text, the list and the accepted ids. This step is plain string work. It makes no model call. A change is applied only if the text to find is still at its start position. Stale or altered changes are skipped and counted.

Both routes are for the operator role and above. Nothing is stored, sent anywhere else or run.

## Limits

- Up to 6000 characters of text and 40 changes per check.
- The text goes to the language model you configured, like a chat message does. With a local model on an offline site it stays on the machine.
- No dictionary is shipped, so there is no new dependency, and it works in the languages your model handles. A model can miss a mistake or suggest a bad change, which is why a person accepts each change.
- The text is treated as data. The prompt tells the model not to follow anything written inside it. The worst a tricked model can do is propose a change that a person has to accept.
- Report templates and charts are separate, later steps.

# AI court persona lenses: a published method, never the person

Status: **library only, nothing calls it yet** (issue #2190, part of the nth agentic system, issue #2079, and the strategy ladder, issue #2157). This page describes `core/court/lenses.py`. It is plain code: no model, no network, no database, no clock and no randomness, and no real person is named in it. It builds the text an agent reads; it does not make an answer true.

## What a lens is

A hard problem can look different when you take the approach of a published method: build a thought experiment first, count before naming a cause, write down what would prove the idea wrong. A lens holds that approach as data:

- the published works it is built from, each with a citation and a date;
- a cut-off date: the lens knows only what existed by then, and says so when asked about anything later;
- the method habits that are written in those works;
- style notes taken from the text.

The orchestrator may use a lens like a strategy of the ladder (`core/court/strategies.py`) when the court is stuck: "approach this the way that published method did". Choosing a lens needs no person's permission. Everything a lens produces is a hypothesis, never a claim: calculations are checked in code, evidence is cited, the step is logged and the proof gates decide.

## What a lens is not

A lens is not the person. It does not copy their knowledge, intuition or skill: those are not in the works, and nobody can measure how close a copy is. So:

- every output carries the label and the list of sources;
- no text is presented as a quotation of a person;
- no voice and no face, and no statements about living people;
- a lens is never testimony and never evidence;
- no public claim that the court "thinks like" anyone without published results from the known-answer cases (issue #2000).

## Lenses are data

A registry is `{"version": 1, "lenses": [record, ...]}`, reviewed in a pull request like the strategies of the ladder. Adding a lens means adding a record, never code, and a lens built from a real person's works belongs in that reviewed registry, not in this code or its tests. The field names and the way refusals are written follow `strategies.py`. A record has these fields:

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | 1 to 40 characters: a lower case letter, then lower case letters, digits, `_` or `-` |
| `name` | yes | printable text, at most 80 characters |
| `text` | no | what the lens is for, printable text, at most 400 characters |
| `sources` | yes | the published works: 1 to 20 sources, each `{"citation", "date"}` |
| `cutoff` | yes | the cut-off date, written `YYYY-MM-DD` |
| `habits` | yes | the method habits written in the works: 1 to 20 distinct texts of at most 400 characters |
| `style` | no | style notes taken from the text: up to 20 distinct texts of at most 400 characters (default none) |

Any other field is refused (`unknown_field`): there is no field for a voice, a face, quotes or a living person. A source has exactly two fields: `citation` (printable text, at most 300 characters) and `date` (`YYYY-MM-DD`). Two sources with the same citation are refused, and so is a source dated after the cut-off: a lens cannot be built from a work it would not know. When only the year of a work is known, write the last day of that year, so the work never looks older than it is. Printable text means no line breaks, so no field can add a line of its own to the instructions, such as a second label.

## The label

Every output carries the label "a perspective based on published works, not the person" and the list of sources. `build_instructions` puts the label on the first line of the text an agent reads and the sources near the end. `label_output` attaches the label, the lens name and the sources to the end of what the agent wrote. Both answers also carry `label` and `sources` on their own, and so does a refusal for the cut-off.

## The cut-off

A lens knows nothing published or found after its cut-off. The caller says what the question needs to know: `knowledge_date`, the date of the latest knowledge the question needs, and `facts`, a list of `{"text", "date"}` the question needs (at most 50, each text at most 400 characters). When either is after the cut-off, the answer is the refusal `after_cutoff`, with `answer`: "This lens knows nothing after its cut-off of ... The question needs knowledge from ..., so this lens cannot answer it." It names the latest date that is needed and the facts after the cut-off. A date on the cut-off is fine; one day later is refused.

Code cannot read a date from a question on its own. When the caller declares nothing, the instructions are built, `declared` is false, and the text still tells the agent its cut-off and to say that it knows nothing after it.

## The quotation rule

A lens output may not present text as a quotation of a person. `check_quotation` refuses a draft with `presented_as_quotation` when words in quotation marks have a verb of saying or a name next to them:

- `"...", said X`, `"..." X wrote`, `"...", she said`;
- `X wrote: "..."`, `as X put it, "..."`;
- `according to X, "..."`, `in the words of X: "..."`;
- `"..." - X`, also with a long dash on the next line.

It reads straight double quotation marks, curly double quotation marks, low opening quotation marks, angle quotation marks and straight single quotation marks. Code cannot tell a real person from an invented one, so every attributed quotation is refused. Words in quotation marks with no attribution (a term, a title) pass. Run it on the draft itself, before the label and the sources are attached: a citation often holds a title in quotation marks.

## Sign-off for public use

Choosing a lens inside the court needs no permission. Using a lens in public needs a human sign-off (issues #1841 and #1943), and so does any public claim about how well a lens helps. This code records the label and the sources in every note so a reviewer can see them; it does not give the sign-off.

## validate_lens

`validate_lens(record)` checks one record and gives it back in a normal form: the sources, habits and style notes in the order given, and `style` always present.

## validate_registry

`validate_registry(registry)` checks a whole registry and gives the lenses back sorted by id. A bad record gives `bad_registry` with `where` and the record's own refusal.

## build_instructions

`build_instructions(lens, question, knowledge_date=None, facts=None)` answers with one of:

- `{"ok": True, "lens", "kind": "hypothesis", "label", "sources", "cutoff", "declared", "instructions", "entries"}`;
- `{"ok": False, "error": "after_cutoff", "lens", "cutoff", "needs", "later", "answer", "label", "sources", "entries"}`.

`lens` may be a record or the answer of `validate_lens`; it is checked again either way. The question is text of at most 4000 characters, where line breaks and tabs are allowed. The instructions hold, in this order: the label, the lens name, its text, the rules (look with the method habits, do not speak as the author, do not present text as a quotation, everything is a hypothesis), the cut-off, the method habits, the style notes, the sources and the question.

Nothing here writes. `entries` holds one record `{"kind": "note", "agent": "", "payload": {...}, "tokens": 0}` that the caller appends to the log with `prooflog.append`, as with the strategy ladder. The payload holds `"lens": "built"` with the id, the label, the cut-off, the citations and `declared`, or `"lens": "refused"` with the cut-off, the date needed and the later facts. A note repeats at most 60 characters of each citation or fact, so every note fits the proof log (at most 20000 characters as JSON, whatever the characters); the full sources are in the answer.

## check_quotation

`check_quotation(draft)` answers `{"ok": True}` or `{"ok": False, "error": "presented_as_quotation", "found", "says"}`. `found` lists what was found in text order (at most 20, each cut to 300 characters), and `says` asks for the text again as a perspective, without quotation marks and attribution. A draft is text of at most 20000 characters, and the check reads at most 1000 characters between one pair of quotation marks.

## label_output

`label_output(lens, draft)` answers `{"ok": True, "lens", "kind": "hypothesis", "label", "sources", "text"}`, where `text` is the draft followed by a blank line, the label, the lens name and the sources. The draft is checked with `check_quotation` first, on its own, so a title in quotation marks inside a citation is never read as a quotation. A draft that presents text as a quotation gives that refusal with the lens id, and nothing is labelled. An empty draft gives `bad_draft`.

## Limits

| Constant | Value | Meaning |
|---|---|---|
| `MAX_LENSES` | 100 | lenses in one registry |
| `MAX_SOURCES` | 20 | sources of one lens |
| `MAX_HABITS` | 20 | method habits of one lens |
| `MAX_STYLE` | 20 | style notes of one lens |
| `MAX_NAME` | 80 | characters of a name |
| `MAX_TEXT` | 400 | characters of a text, a habit, a style note or a fact |
| `MAX_CITATION` | 300 | characters of a citation |
| `MAX_QUESTION` | 4000 | characters of a question |
| `MAX_FACTS` | 50 | dated facts of one question |
| `MAX_DRAFT` | 20000 | characters of a draft that is checked for quotations |
| `MAX_QUOTE` | 1000 | characters between one pair of quotation marks that the check reads |
| `MAX_NOTE_CUT` | 60 | characters of one citation or fact that a note for the log repeats |
| `MAX_SHOWN` | 20 | items of one list in an answer or a note |
| `MAX_CUT` | 300 | characters of one text that an answer repeats |

## Error codes

- `bad_lens`: the record is not a dictionary.
- `unknown_field`: a field that is not in the table above.
- `missing_field`: a required field is missing.
- `bad_id`, `bad_name`, `bad_text`, `bad_cutoff`, `bad_sources`, `bad_habits`, `bad_style`: that field is wrong.
- `bad_source`: one source is wrong; `index` says which.
- `duplicate_source`: two sources have the same citation.
- `source_after_cutoff`: a source is dated after the cut-off.
- `bad_registry`: the registry is not shaped as described, or one record is wrong.
- `duplicate_lens`: two lenses have the same id.
- `too_big`: more items or characters than the limits allow; `what` and `limit` say which.
- `bad_question`: the question is not printable text.
- `bad_knowledge_date`: the knowledge date is not a date written `YYYY-MM-DD`.
- `bad_facts`, `bad_fact`: the facts are not a list, or one fact is wrong.
- `after_cutoff`: the question needs knowledge after the cut-off; see `build_instructions`.
- `bad_draft`: the draft is not text.
- `presented_as_quotation`: the draft presents text as a quotation; see `check_quotation`.

## Not built

- How well lenses help. It is to be measured on the published known-answer cases (issue #2000), with the failures published, not assumed. That needs a model and runs; nothing here measures it, so no result is claimed.
- A bridge that turns a lens into a record of the strategy ladder. The orchestrator does not call lenses yet.
- A check for statements about living people, and the voice and face rules of the consent issue.
- The human sign-off for public use (issues #1841 and #1943).
- Reading a date from the question text on its own.

## What it does not do

It does not run an agent or call a model, and it does not decide whether an answer is true. The quotation check reads patterns, not meaning: indirect speech ("she wrote that the fen was patient"), a quotation without a verb of saying or a name next to it, and single quotation marks around a word with an apostrophe are not caught. It trusts the registry it is given: a pull request review keeps the citations, dates and habits honest. It cannot tell whether a habit is really written in the works, or whether a citation is real.

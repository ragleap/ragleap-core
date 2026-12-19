# Court forensic checkers

Stage C2 of the AI court (see ai-court.md). Plain code in `core/court/forensics.py`: **no model, no network, no files**. A judge can cite what these return. Nothing calls them yet; the court that will (stage C4) is not built. They are functions only: no route, no setting, no schema.

Rules for every function: it takes plain data and returns a plain dict with `ok`; it never raises on bad input (it returns `{"ok": false, "error": code}`); it refuses input that is too big; numbers are exact fractions, never floats; regular expressions are not used on untrusted text; text is never run as code.

## calculate

`calculate(expression, places=12)` evaluates `+ - * /`, `**` with a whole exponent from -64 to 64, parentheses, `abs`, `min` and `max`, exactly. `0.1 + 0.2` is exactly `3/10`. The decimal is rounded half to even, with at most 30 places. Limits: 500 characters, 200 syntax nodes, results up to 20000 bits, literals up to 400 characters. Anything else (names, attributes, comparisons, strings, other operators and functions) is refused with a code such as `syntax_not_allowed` or `function_not_allowed`. Other codes: `empty`, `too_long`, `too_complex`, `too_big`, `division_by_zero`, `exponent_not_allowed`, `not_a_number`, `not_an_expression`.

## check_equation

`check_equation(left, right, relative_tolerance=None)`: are two expressions equal? Without a tolerance they must be exactly equal. With a tolerance (for example `"0.01"`) they may differ by that share of the larger absolute value. Returns both decimals, the difference and whether it is exact.

## convert

`convert(value, from_unit, to_unit, places=12)` with exact factors for length (`m km cm mm mi yd ft in nmi`), mass (`kg g lb oz`), time (`s min h day`) and speed (`m/s km/h mph kn`). Units of different kinds give `dimension_mismatch`; an unknown unit gives `unknown_unit`.

## describe

`describe(values, places=12)`: count, sum, mean, median, minimum, maximum, population and sample variance (exact) and standard deviations (decimals). Up to 10000 values; numbers may be given as text such as `"1/3"`.

## check_timeline

`check_timeline(events, constraints=None)` looks for impossible things. Events are `{"id", "start", optional "end", optional "actor"}` with ISO times; constraints are `{"first", "then", "min_gap_seconds"}`. Findings: `duplicate_id`, `bad_time`, `end_before_start`, `mixed_timezones`, `overlap` (one actor in two places at once; touching is not an overlap), `unknown_event`, `bad_constraint`, `order_violation`. An empty list of findings means only that none of these were found. Up to 2000 events.

## find_quote

`find_quote(quote, document, min_ratio=0.9)`: is this text really in that document? Case, white space, curly quotes, dashes and quotation marks around the quote do not matter; wording does. Found: positions in the document. Not found: and, when one sentence is close, the nearest sentence with its ratio, so a person can look. Quotes shorter than 8 characters are refused (they match anything). Documents up to 5 million characters.

## numbers_in

`numbers_in(text)` reads every figure by hand: `1,234,567`, `12.5`, a leading minus. The digits of a name such as `S12` (an evidence id) are not figures; a number inside brackets is. Digits of any script are read (Arabic-Indic, full-width and so on), so a figure cannot be hidden by writing it in other digits. A superscript, subscript or circled digit that stands alone is read as a figure; after a letter or a digit it is a unit or an exponent (`50 m` with a superscript two, or 10 with a superscript two) and is not. A run of up to 20000 digits is read exactly; a longer run is returned with the value `None` (it cannot be read safely, and it is never skipped).

## check_numbers

`check_numbers(answer, evidence_texts, computed=())`: every figure in an answer must appear in the evidence or be a computed value (given as numbers, not formulas). Returns the figures that do not, with their position. The sign is ignored (a fall of 5 and -5 are the same figure). It does not judge whether a figure is used correctly, only whether it has support. A figure in the answer that cannot be read (more than 20000 digits) is reported with the code `unreadable_number`.

## decimal_string and parse_number

Helpers: `decimal_string(fraction, places)` writes an exact fraction as a decimal; `parse_number(text)` reads `12`, `-0.25`, `3/4` or `1e3` exactly (exponent up to 30) and returns nothing for anything else. A whole number with more than 400 digits also returns nothing. A value too long to print in full (more than about 3900 digits) is written by `decimal_string` in scientific form, such as `3.333333333333E+4999`.

## What these do not do

They do not prove that an answer is right. They check numbers, dates, quotes and arithmetic, and say what they found. A timeline with no findings can still be wrong; a figure with support can still be misused. The court's judges weigh these results with the rest of the evidence.

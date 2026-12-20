# AI court checks: date readings, text comparison and numbers in a translation

Status: **library only, nothing calls it yet** (part of issue #1988, humanities, law, history and language, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/dates_text.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Language checks on documents in a case file. `normalize_date` gives every valid reading of a written date such as `03/04/2020`, so a person sees that it can mean 3 April or 4 March. `compare_texts` shows exactly which lines or words differ between two versions of a text, with positions and an exact similarity ratio. `number_consistency` lists the numbers that appear a different number of times in a text and its translation. Every answer reads "under these stated conventions the calculation gives X". Each result is a signal for a person, not a finding.

## What it does not do

It never guesses a locale, a country or which reading of a date the writer meant. It never names or identifies a person, and it does not judge who wrote a text: authorship belongs to issue #1992, which is gated.

Not built in this slice of #1988:

- name normalization: names belong to people, and matching them is identification;
- authorship or style comparison (issue #1992);
- dating a document by its spelling, units or coinage;
- translation checks beyond numbers: names, terms, dates and meaning;
- dates written with a weekday, without a day, with the year first in words, in calendars other than the Gregorian, or with month names in languages other than English.

## normalize_date

`normalize_date(text, conventions)` reads a written date of at most 64 characters and returns every valid reading as an ISO date `"YYYY-MM-DD"`.

`conventions` is a dictionary with exactly these fields. None has a default; a missing or unknown field is refused.

- `orders`: the orders to try for a numeric date, 1 to 3 of `ymd` (year, month, day), `dmy` (day, month, year) and `mdy` (month, day, year), no repeats. List all three when the document gives no convention. List one when the caller knows the document's convention and can say where from.
- `source`: why these orders, as text of 1 to 500 characters, for example `"document dated in the UK"` or `"no order stated in the document"`. It is echoed, not checked.
- `pivot`: `None`, or a whole number from 1 to 9900. A two-digit year is read only with a pivot P, as the one year from P to P + 99 that ends in those two digits: with P 1950, `49` is 2049 and `50` is 1950. Without a pivot every reading with a two-digit year is dropped.

The forms read, in ASCII only:

- `iso_8601`: `YYYY-MM-DD` with four, two and two digits and hyphens. It is always read as year, month, day, whatever the orders, because ISO 8601 fixes that order.
- `numeric`: three groups of 1 to 4 digits split by the same separator twice, `/`, `-` or `.`, for example `3/4/2020`, `03-04-02` or `3.4.2020`. Each order in `orders` is tried.
- `month_name`: an English month name in full or as its first three letters (and `Sept`), in any letter case, with an optional final period, then a day and a year: `3 April 2020`, `3rd Apr. 2020`, `April 3, 2020` or `3-Apr-2020`. The day may carry the ordinal suffix `st`, `nd`, `rd` or `th`; a wrong suffix such as `3th` is dropped with `ordinal_suffix_mismatch`. The orders do not apply.

Anything else is refused with `unknown_form`: a year or month alone, 8 digits without separators, mixed separators, en dashes, digits of other scripts or full-width digits, and letters outside ASCII.

A reading is dropped, with its `order` and `reason`, when a part cannot be what the order says: `two_digit_year_needs_pivot`, `year_digits` (a year of 1 or 3 digits), `year_out_of_range` (year 0), `month_digits`, `month_out_of_range`, `day_digits`, `day_out_of_range` (with `days_in_month`) or `ordinal_suffix_mismatch`. Month lengths and leap years follow the Gregorian rule: a leap year is divisible by 4, except years divisible by 100 that are not divisible by 400.

The result gives `form`, the `conventions` echoed, the kept `readings` (each with its `order` and `date`), the distinct `dates` in the order found, their `count`, `ambiguous` (more than one distinct date), the `dropped` readings, `orders_not_tried` (the orders the caller left out), the `signals`, a `summary` that starts "Under these stated conventions the text gives", the `assumptions` and the `notes`. Two orders that give the same day, as in `04/04/2020`, are one reading, not an ambiguity. The signals are `ambiguous_date` with the `count`, and `two_digit_year` with the `pivot` when a kept reading used it. When no reading is valid the call is refused with `no_valid_reading`, and the refusal still carries the `form`, the `dropped` readings and `orders_not_tried`.

Sources for the forms and the published examples in the tests (each page fetched on 2026-12-20):

- W3C Internationalization, "Date formats" (https://www.w3.org/International/questions/qa-date-format, latest edit 2016-01-22). It says the format MM/DD/YY is unique to the United States, most of Europe uses DD/MM/YY and Japan uses YY/MM/DD, and that the separators may be slashes, dashes or periods. It asks how a reader should take `03/04/02` and says "2003-04-02 is clearer than 03/04/02". The tests read `03/04/02` with all three orders and pivot 1950 and get three readings: 2003-04-02, 2002-04-03 and 2002-03-04. The page states only 2003-04-02; the other two readings and the pivot are the test's own work.
- RFC 3339, section 5.7 and Appendix C (https://www.rfc-editor.org/rfc/rfc3339.txt). Section 5.7 gives the maximum day number of each month, 28 for February in a normal year and 29 in a leap year; Appendix C gives the leap year rule. The tests check 2000-02-29 and 2004-02-29 as valid and 1900-02-29 and 2100-02-29 as dropped.

## compare_texts

`compare_texts(a, b, unit)` compares two texts by `lines` or `words` with Python's difflib `SequenceMatcher` (autojunk off). Lines are split at the line feed only, so a carriage return before it stays part of the line, and a final line feed does not start an empty line. Words are runs of characters that are not white space, as Python's `str.isspace` defines it. Tokens are compared exactly: letter case, white space inside a line and Unicode forms all count.

Every change in `changes` gives its `op` (`inserted`, `deleted` or `changed`), `a_tokens` and `b_tokens` (token ranges, start included and end excluded), `a_chars` and `b_chars` (character ranges in each text; an empty range is the point where the change goes) and `a_text` and `b_text`. The result also gives `a_tokens` and `b_tokens` counts, `matched_tokens`, `counts` of each op, `identical` (the texts are the same string), `identical_after_nfc` (the same after Unicode NFC normalization, a sign that only the encoding of some characters differs), a `summary`, the `assumptions` and the `notes`.

The `ratio` is 2 times the matched tokens over the tokens in both texts, the measure difflib's `ratio()` uses, given as an exact fraction in `exact` and a 12-place `decimal`. Two texts with no tokens give 1. difflib finds the longest matching run first and repeats on the pieces either side. That is not always the smallest set of changes, and swapping the two texts can change the matched tokens and the ratio. (The tests show `a b c c b` against `b c a a b` giving 2/5 one way and 3/5 the other.)

Source: the Python difflib documentation (https://docs.python.org/3/library/difflib.html, fetched on 2026-12-20), which defines ratio as 2.0*M / T. The tests reproduce its `get_opcodes()` example (`qabxcd` against `abycdf`, written as words). They also use the inputs of its `Differ` example (four lines of the Zen of Python against four edited lines) line by line; that answer (the first line kept, the other three changed, ratio 1/4) is derived by the test, not published, because `Differ` shows its output differently.

## number_consistency

`number_consistency(a, b, a_marks, b_marks)` reads the numbers in two texts, for example a source text and its translation, and lists the values that appear a different number of times. `a_marks` and `b_marks` each have exactly the fields `decimal` (`point` or `comma`) and `source` (text of 1 to 500 characters, for example the language of the text). None has a default. With `point`, `1,234.5` is 1234.5; with `comma`, `1.234,5` is 1234.5. A thousands separator is read only in groups of three digits.

Numbers are read by `forensics.numbers_in`, which also reads digits of other scripts. Values are compared exactly and without their sign. Digits right after a letter or underscore, such as `S12`, are a name, not a number. A space or apostrophe thousands separator is not read, so `1 234` is two numbers, and a number written in words is not read.

The result gives the `marks` echoed, `a_numbers` and `b_numbers` (numbers read), `distinct_values`, `matched_values`, the `differences` (each with the exact `value`, `a_count`, `b_count`, `a_positions` and `b_positions`, in the order first seen in a and then b), the `unreadable` numbers in each text (longer than 100 characters, with their first 40 characters and position), the `signals` (`number_mismatch` and `unreadable_number`, each with a `count`), a `summary` that starts "Under these stated decimal marks", the `assumptions` and the `notes`. A difference is a signal for a translator, not a finding of an error: a translation may write a number in words, convert a unit, round, or repeat or drop a figure on purpose. The tests for this function are synthetic.

## Limits

Date texts of at most 64 characters, sources of at most 500 characters, a pivot from 1 to 9900 and dates in the years 1 to 9999. Texts of at most 200000 characters and at most 20000 tokens each. Before difflib runs, the work bound (3 times the tokens of a plus the pairs of equal tokens) times (the smallest of the tokens of a, the tokens of b and the pairs, plus 1) may not exceed 50000000, because difflib's search can take time that grows with the cube of the tokens when few distinct tokens repeat. A step through a token of a costs about three times a pair in timing runs, so it counts 3. At the limit the slowest inputs found took about 1 second. In timing runs on this repository's court pages, about 1700 words or 1200 lines on each side fit; equal token lists skip difflib. A number longer than 100 characters is listed as unreadable.

## Error codes

`bad_text`, `bad_conventions`, `unknown_form`, `no_valid_reading`, `bad_unit`, `bad_marks` and `too_big`. `bad_text` gives the `field` (`a` or `b`) in `compare_texts` and `number_consistency`. `bad_conventions` gives the `field` that is missing or wrong, or `unknown` for a field that is not one of the conventions fields. `bad_marks` gives the `field` (`a_marks` or `b_marks`). `too_big` gives the `field` for a text that is too long or has too many tokens, or the `work` when the difflib bound is exceeded.

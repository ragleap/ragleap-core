# AI court checks: ciphers, encodings and check digits

Status: **library only, nothing calls it yet** (part of issue #1981, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/ciphers.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Historical mysteries, anonymous messages and evidence that looks encrypted. The module measures a text (letter counts, index of coincidence, entropy, repeated runs of letters) and says which classical reading the counts are consistent with, with the evidence numbers and the thresholds. It runs the classical ciphers with a key the caller supplies, so a person can check a claimed decryption. It checks base64 and hex text and the check digits of Luhn numbers, ISBNs, IBANs, GS1 product numbers, ISSNs and North American VINs, computes CRC-32 checksums, and returns facts about them.

## What it does not do

It does not break modern encryption. It does not guess keys or passwords and does not try keys against any account. The only key it ever tries by itself is each of Caesar's 26 shifts, a classical check. It does not reach any system. It does not hash: CRC-32 in `checksum` is an error-detecting checksum, not a cryptographic hash, and the evidence ledger (`core/court/ledger.py`, see court-ledger.md) already records sha256 for the chain of custody (#1848). A reading such as "consistent with a simple substitution cipher" holds under the listed assumptions and thresholds only. It does not name an author, a cause or a match; a qualified human expert signs anything that does (#1996).

## Exact and approximate results

The index of coincidence and the chi-squared statistics are exact fractions; each is shown with an exact form and a decimal with 12 places. The Shannon entropy is irrational in general: it is computed with 60 digits and rounded to 12 significant digits, and the counts are returned so a reader can compute it again. Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact.

## Reference table

`classify` and `caesar_shifts` take the reference as an explicit table name and version, for example `("english-letter-counts", "1")`, read through `core.court.reference_tables.lookup` (see court-reference-tables.md). That table holds Peter Norvig's published English letter counts from the Google Books Ngrams corpus. Each reference share is a count divided by the sum of the 26 counts. An unknown table or version is refused; the latest table is never substituted. The result carries the table's name, version, source and source date.

## Functions

## letter_profile

`letter_profile(text, alphabet)` counts the letters of the alphabet (A to Z unless given) after upper-casing the text, and returns the counts, the index of coincidence (sum of n_i * (n_i - 1) over N * (N - 1)) with the value for a uniform alphabet, the Shannon entropy in bits per letter with its formula and the maximum for the alphabet, and the repeated runs of 3 to 5 letters. Each repeat lists its positions (counted in letters of the alphabet only, starting at 1), the spacings between them and their greatest common divisor. Spacings that share a factor are the Kasiski signal for a repeating key of that length; short repeats also happen by chance.

## classify

`classify(text, table, version, min_letters, language_ic_floor, random_ic_ceiling, max_distance)` says which classical reading the letter counts are consistent with. An index of coincidence at or above the language floor (0.055 unless given) means one fixed alphabet. Then the distance between the text's letter shares and the reference shares is measured twice, letter by letter and with both lists sorted; a distance is the chi-squared statistic divided by the number of letters. A letter-by-letter distance at most `max_distance` (0.5 unless given) reads as `plain_or_transposition`; otherwise a sorted distance at most `max_distance` reads as `simple_substitution`; otherwise `none_of_these`. An index at or below the random ceiling (0.047 unless given) reads as `polyalphabetic_or_random`. An index between the two reads as `between_thresholds`, with no reading given. At least 300 letters are needed unless `min_letters` says otherwise. Chance alone gives a distance of about 25 divided by the number of letters (the 25 degrees of freedom of 26 letters); the result shows it as `chance_distance`, and a reading is weak when it is near `max_distance`. The result gives the reading as a sentence that starts "Under these assumptions", the evidence numbers, the thresholds used and the reference table.

The default thresholds are this module's own choices, not values from a published source. In the tests they separate the Gettysburg Address, Caesar and mixed-alphabet substitutions of it, and Vigenere encryptions of it with 3 to 7 letter keys, and they give the expected reading for every 300-letter window of it. A very short key (two letters, one of them `A`) can keep the index above the floor. Short texts and unusual texts (lists, names, other languages) can fit a reading by chance or fail to fit any.

## caesar

`caesar(text, shift, direction)` runs the Caesar cipher with a supplied shift of 0 to 25. `encode` moves each letter A to Z forward, `decode` moves it back. Case is kept and other characters are left as they are.

## caesar_shifts

`caesar_shifts(text, table, version)` decodes the text with each of the 26 shifts and ranks them by the exact chi-squared statistic of the decoded letter counts against the reference table, smallest first. The first shift is the one whose counts are closest to the reference; on a short text it can be the wrong one. No other key is tried.

## vigenere

`vigenere(text, key, direction)` runs the Vigenere cipher with a supplied key of letters A to Z (either case). Each key letter shifts a text letter by its place in the alphabet (A = 0). Other characters are left as they are and do not use up the key.

## columnar_transposition

`columnar_transposition(text, key, direction)` writes the text in rows under a supplied keyword and reads the columns in the alphabetical order of the key letters (equal letters from left to right). The last row may be short: nothing is added. Every character counts, spaces included, so remove spaces first if the source did. The result lists the column order.

## check_encoding

`check_encoding(text, encoding)` checks whether the text is valid `base64` (RFC 4648 section 4, padded, no spaces or line breaks) or `hex` (RFC 4648 section 8, either case, no spaces). It returns `valid`, a `reason` when it is not (`length_not_a_multiple_of_4`, `bad_padding`, `character_outside_alphabet`, `odd_length` or `does_not_decode`), the number of decoded bytes and the decoded text when the bytes are UTF-8. An invalid text is a fact, not a refusal. Text can be valid in more than one encoding (hex digits are also base64 characters); being valid does not show that the text was meant as that encoding.

## check_digit

`check_digit(value, scheme)` checks the check digit of a number written as text. Spaces and hyphens are removed first. It returns whether the check digit is valid, the digit given, the digit expected and the weighted sum of the other digits. Every scheme returns the same keys. Passing the check does not show that the number was issued, is in use or belongs to anyone: a valid check digit says the number is well formed, nothing more. The schemes:

- `luhn`: payment cards and other identifiers, 2 to 64 digits.
- `isbn10`: the last character may be `X` (either case).
- `isbn13`: 13 digits, weights 1 and 3.
- `iban`: an International Bank Account Number (ISO 13616), either case. The shape checked is 2 letters, 2 digits, then 1 to 30 letters or digits. The country code and its 2 check digits move behind the rest with the check digits set to 00, each letter becomes a number (A = 10 to Z = 35), and the expected check digits are 98 minus the remainder of that number divided by 97 (ISO 7064 MOD 97-10), a pair from 02 to 98. Valid means the whole IBAN, rearranged the same way with its own check digits, leaves remainder 1. Check digits 00, 01 and 99 can also leave remainder 1; Wikipedia's IBAN article says the standard is silent on whether they may be used, so they are reported as valid, with `check_digit_expected` showing the usual pair. For `iban` the `weighted_sum_without_check_digit` field holds that remainder. The length for each country and whether the country code is in use are not checked.
- `ean13` and `upca`: GS1 numbers of 13 digits (EAN-13, GTIN-13) and 12 digits (UPC-A, GTIN-12), GS1 mod 10. From the right, the digit next to the check digit has weight 3, the next weight 1, and so on; the check digit brings the weighted sum up to a multiple of 10. A valid check digit does not show that the company prefix was licensed by GS1 or that the number is on any product.
- `issn`: an International Standard Serial Number of 8 characters, mod 11. The first 7 digits get weights 8 down to 2; the check digit is 11 minus the remainder of the sum divided by 11 (0 when the remainder is 0), and a check value of 10 is written `X` (either case). A valid check digit does not show that the ISSN was assigned or which publication it belongs to.
- `vin`: a 17-character Vehicle Identification Number, either case, made of digits and the letters A to Z except I, O and Q. Each letter becomes a value (A to H are 1 to 8, J to N are 1 to 5, P is 7, R is 9, S to Z are 2 to 9), each position has a weight (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2), and the remainder of the weighted sum divided by 11 is the check digit in position 9, written `X` for 10. This is the North American rule (US 49 CFR 565.15, which applies to vehicles for the United States). The Wikipedia VIN article says the check digit is compulsory in North America and China but not in Europe, so a VIN from elsewhere can fail it and still be the number on a real vehicle. Any allowed character in position 9 is read; one that is not a digit or `X` is simply not valid. A valid check digit does not show that the VIN was assigned, which vehicle carries it or who owns it.

Sources for the rules and the published examples in the tests (each page fetched on 2026-12-19):

- `iban`: the English Wikipedia article "International Bank Account Number" (https://en.wikipedia.org/wiki/International_Bank_Account_Number), which cites ISO 13616 and ISO/IEC 7064 MOD 97-10, gives the example GB82 WEST 1234 5698 7654 32 and describes generating check digits as 98 minus the remainder, in the range 02 to 98.
- `ean13`: the English Wikipedia article "International Article Number" (https://en.wikipedia.org/wiki/International_Article_Number), which cites the GS1 US check digit calculator and works the example 4006381333931 (weighted sum 89). GS1's own check digit pages (gs1.org) refused the fetch with HTTP 403, and the GS1 US pages that loaded give no weights or example.
- `upca`: the English Wikipedia article "Universal Product Code" (https://en.wikipedia.org/wiki/Universal_Product_Code), which works the example 036000291452 (weighted sum 58).
- `issn`: the ISSN International Centre page "What is an ISSN?" (https://www.issn.org/understanding-the-issn/what-is-an-issn/), which says the eighth digit is a check digit from a modulus 11 algorithm, may be `X` for 10, and gives the examples 0317-8471 and 1050-124X. The weights 8 to 2 are from the English Wikipedia article "International Standard Serial Number" (https://en.wikipedia.org/wiki/International_Standard_Serial_Number), which works 0378-5955 (weighted sum 160).
- `vin`: 49 CFR 565.15(c), read on the Cornell LII copy (https://www.law.cornell.edu/cfr/text/49/565.15), which gives the values (Table III), the weights (Table IV), the X rule (Table V) and the worked sample 1G4AH59H?5G118341 with weighted sum 411 and check digit 4 (Table VI); 49 CFR 565.2 (https://www.law.cornell.edu/cfr/text/49/565.2) for the vehicles it applies to. The English Wikipedia article "Vehicle identification number" (https://en.wikipedia.org/wiki/Vehicle_identification_number) works 1M8GDM9AXKP042788 (weighted sum 351, remainder 10, check digit X).

## checksum

`checksum(data, kind, expected)` computes the `crc32` checksum of bytes, or of text encoded as UTF-8, with the standard library's `zlib.crc32`. This is CRC-32/ISO-HDLC in the RevEng catalogue (polynomial 0x04C11DB7, reflected, initial value and final XOR 0xFFFFFFFF); a test checks `zlib.crc32` against the catalogue's published check value. It returns the number of bytes and the value as 8 lower-case hex digits. When `expected` is given (exactly 8 hex digits, either case) it also returns whether the value matches; otherwise `matches` is `None`. Text that cannot be written as UTF-8 (a lone surrogate) is refused. CRC-32 catches accidental changes such as a flipped bit. It is not a cryptographic hash: anyone can make different data with the same CRC-32, so a match does not show that the data is genuine or unchanged on purpose. For the chain of custody the evidence ledger records sha256.

Source: the RevEng "Catalogue of parametrised CRC algorithms" (https://reveng.sourceforge.io/crc-catalogue/17plus.htm, fetched on 2026-12-19) lists CRC-32/ISO-HDLC with check value 0xCBF43926, and its legend (https://reveng.sourceforge.io/crc-catalogue/legend.htm) defines the check value as the CRC of the string "123456789".

## Limits

At most 100000 characters of text, keys of at most 100 letters, alphabets of 2 to 64 characters, repeated runs of 3 to 5 letters with at most 100 repeats and 50 positions each shown, Luhn numbers of at most 64 digits, IBANs of at most 34 characters, and at most 1000000 bytes (or characters of text) for `checksum`. `classify` needs 300 letters unless told otherwise.

## Error codes

`bad_text`, `too_big`, `bad_alphabet`, `too_few_letters`, `bad_reference_table`, `bad_threshold`, `bad_min_letters`, `bad_shift`, `bad_direction`, `bad_key`, `bad_encoding`, `bad_value`, `bad_scheme`, `bad_data`, `bad_kind` and `bad_expected`.

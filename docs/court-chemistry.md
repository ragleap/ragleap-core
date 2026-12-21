# AI court checks: chemistry arithmetic

Status: **library only, nothing calls it yet** (part of issue #1984, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/chemistry.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Chemistry figures in a case are often simple arithmetic on reported numbers: a formula and its molar mass, a stock solution and its dilution, a concentration in grams per litre and the same in moles per litre. A wrong molar mass or a slipped factor of 1000 can change a conclusion. This module redoes that arithmetic exactly, from the reported figures and a pinned reference table, and says "under these assumptions the calculation gives X".

## What it does not do

It does arithmetic on figures that are already reported. It does not say what a substance is, what caused anything, or whether an amount was harmful. A qualified human expert signs anything that names a cause, a person or a match (#1996).

Not built yet: comparison of a reported spectrum or peak list with a reference table (#1997) and toxicology dose arithmetic. They are separate slices of #1984.

Never built: synthesis routes, reaction recipes, or quantities for making any substance (#1999). The functions here take a formula and reported amounts, and give a molar mass, a concentration or a volume. They do not plan a preparation.

## Exact and approximate results

Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact. Element counts are whole numbers. A molar mass is the exact sum of count times atomic weight. Dilution results and concentration conversions are exact fractions. Each value is shown as an exact form and a decimal with 12 places.

A molar mass also comes with exact bounds, `low` and `high`. They add every element's plus-or-minus from the table in the same direction, the widest case the table allows. On its standard atomic weights page (https://www.ciaaw.org/atomic-weights.htm), CIAAW reads a value plus or minus U in the full table as the range in which the atomic weights of normal materials are expected to lie. The abridged page does not say how to read its plus-or-minus; reading it the same way is this module's choice, and it is listed as an assumption. Elements with footnote `g` or `m` can fall outside it; the result lists those footnotes for each element in the formula.

The molar mass in g/mol takes the molar mass constant as exactly 1 g/mol. The 2022 CODATA value is 1.000 000 001 05(31) g/mol, a relative difference of about 1e-9, far below the table's plus-or-minus. This is listed as an assumption in every molar mass result.

## The reference table

Atomic weights come from table `standard-atomic-weights`, version `1`, in `core/court/reference_tables.py`, which holds the CIAAW Abridged Standard Atomic Weights 2024 (see court-reference-tables.md). The table name and version are arguments: an unknown version is refused, and the latest table is never substituted. Every molar mass result echoes the table's name, version, source and source date. These are the abridged values, not the interval standard atomic weights and not conventional values. Elements without a standard atomic weight (such as Tc and Pm) are refused with `no_atomic_weight`.

## Quantities

`dilution`, `mass_concentration_to_molar` and `molar_to_mass_concentration` take each quantity as a dictionary with exactly three keys: `value` (a positive exact number), `unit` (a label) and `source` (the evidence locator the figure came from, for example a ledger entry). The source is echoed, not verified.

## Functions

## parse_formula

`parse_formula(text)` reads a formula such as `C6H12O6`, `Ca(OH)2` or `CuSO4·5H2O` and returns exact element counts in Hill order (carbon, then hydrogen, then the rest alphabetically; without carbon, all alphabetically), the Hill formula, the number of atoms and the parts of a hydrate. Element symbols are the 118 IUPAC symbols, with the case as written: `Co` is cobalt and `CO` is carbon and oxygen. Round brackets may nest. A hydrate dot is `·` (U+00B7) or `.`, and the part after a dot may start with a whole-number multiplier, as in `5H2O`. Anything else is refused: spaces, charges, square brackets, lower-case symbols, Unicode subscripts, a count of zero or with a leading zero, and a leading coefficient such as `2NaCl`. A bad character or an unknown symbol comes with its position (counted from 0).

## molar_mass

`molar_mass(formula, table, version)` gives the molar mass of a formula in g/mol: the exact sum of count times atomic weight, the bounds `low` and `high`, one row per element with its count, atomic weight, plus-or-minus and subtotal, the CIAAW footnotes of the elements present, and the table. The only table it accepts is `standard-atomic-weights`.

## dilution

`dilution(c1, v1, c2, v2)` solves C1 V1 = C2 V2 for the one quantity given as `None` (`c2` and `v2` are `None` unless given). Units are labels the caller states, such as `M`, `mol/L`, `mg/L`, `L` or `mL`. Both concentrations must carry the same label and both volumes the same label; the answer is in that label. No unit is converted, so the labels only need to match each other. The result gives `solved_for`, the exact value, the unit, the inputs with their sources and `direction`: `dilution` when C2 is below C1, `concentration` when it is above, `none` when they are equal. It assumes the amount of solute is the same before and after and that V2 is the final volume of the solution as stated or measured. Volumes of mixed liquids do not always add up.

`core/court/dimensions.py` handles length, mass and time only, so it is not used for volumes or concentrations here.

## mass_concentration_to_molar

`mass_concentration_to_molar(mass_concentration, formula, table, version, to_unit)` turns a mass concentration in `g/L`, `mg/L` or `mg/mL` into an amount concentration in `mol/L` or `mmol/L` (`mol/L` unless given) by dividing by the molar mass of the formula from the table. The factors are exact: a `mg/L` is 1/1000 `g/L`, a `mg/mL` is one `g/L` and a `mmol/L` is 1/1000 `mol/L`. The result gives the value, bounds `low` and `high` from the molar mass bounds, the molar mass used, the input with its source, the table and the footnotes. The reported concentration is taken as exact; the bounds cover the atomic weights only. It assumes the concentration refers to the substance with this formula only.

## molar_to_mass_concentration

`molar_to_mass_concentration(molar_concentration, formula, table, version, to_unit)` is the inverse: an amount concentration in `mol/L` or `mmol/L` times the molar mass gives a mass concentration in `g/L`, `mg/L` or `mg/mL` (`g/L` unless given), with the same bounds, echoes and assumptions.

## Limits

Formulas of at most 200 characters, brackets nested at most 4 deep, counts and multipliers of at most 1000, at most 100000 atoms in a formula, and at most 5 parts joined by hydrate dots. Input numbers have at most 256 bits in numerator and denominator. Unit labels have 1 to 20 printable ASCII characters with no spaces, and sources at most 500 characters. A formula over a limit gives `too_big`.

## Error codes

`bad_formula`, `bad_character`, `unknown_element`, `bad_count`, `unbalanced_parentheses`, `empty_group`, `leading_coefficient`, `empty_part`, `too_big`, `bad_table`, `unknown_table_version`, `no_atomic_weight`, `need_one_unknown`, `bad_quantity`, `bad_value`, `bad_unit`, `unknown_unit`, `missing_source` and `unit_mismatch`.

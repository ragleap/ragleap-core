# AI court mathematics: links inside one case

Status: **library only, nothing calls it yet** (issue #1979, part of the mathematics and science toolkit, issue #1973). This page describes `core/court/graph.py`. It is plain code: standard library only, no network, no database, no files and no model. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Many cases come down to who sent what to whom: payments between accounts, goods between warehouses, files between devices. This module answers plain questions about those records. Which items are linked at all? Through which chain of links? Did transfers go round in a loop? Does the money in and out of each item match what someone claimed?

## A link

```json
{"from": "acct-1", "to": "acct-2", "ref": "E1", "amount": "1000", "unit": "EUR"}
```

- `from` and `to`: opaque item ids (letters, digits and `_ . : -`, up to 60 characters). Use a case-local id, not a person's name.
- `ref`: the evidence item that records the link (`E1`, `E2`, ...), as the ledger writes it. A link without one is refused, and every result lists the refs behind each step.
- `amount` (optional): an exact number written as text, never negative. A float is refused because it is not exact.
- `unit` (optional): a short label such as `EUR`.

Unknown fields are refused, so a misspelled field cannot pass silently. Several links between the same two items are one step that lists all their refs.

## What it does not do

A link is what the cited evidence records between two items. It is not a relationship and it is not evidence of wrongdoing. An item on many paths or in a loop can simply be a bank, a shop or a school. Being central does not make an item suspicious. This module works inside one case only and never reads across cases (#1936). It does not score items: no centrality, no communities and no link prediction, because a score of an item can become a score of a person (#1841). Nothing here decides anything about a person.

## Functions

## components

`components(edges)` returns the groups of items joined by any chain of links, ignoring direction, with the evidence refs in each group. The largest group comes first.

## paths

`paths(edges, start, end, directed, max_length, limit)` returns the shortest chains of links from `start` to `end`, and every chain that does not repeat an item, up to `max_length` steps (12 unless given). Each list stops at `limit` (100 unless given) and then says `shortest_truncated` or `paths_truncated`. With `directed=False` a link can be followed both ways.

## cycles

`cycles(edges, max_length, limit)` returns the directed loops: chains that come back to where they started without repeating an item. Each loop is listed once, starting from its smallest item. When every step of a loop has amounts in one unit, `smallest_amount` is the most the records allow to have gone all the way round. A loop in the records shows that transfers went round; it does not show that the same money did, or why.

## flow_balance

`flow_balance(edges, expected)` gives the exact inflow, outflow and net (in minus out) of every item. Every link needs an amount, all in one unit. `expected` maps an item to a net figure someone claimed; every claim that does not match the records is listed under `mismatches`. The result assumes that every transfer in the case is in the list: one that is missing changes every net figure it touches.

## Limits

Amounts and totals are exact fractions, each with an exact form and a decimal form with 12 places. A fraction with more than 12000 bits in its numerator or denominator is too long to print; its exact form is then shown as `too large to show` and only the decimal is given.

At most 2000 links, 100 results per list, 12 steps per path or loop, and 200000 search steps; a search that reaches the step limit stops and says it was truncated. A unit is at most 20 characters.

## Error codes

- `bad_edges`: not a list, or more than 2000 links.
- `bad_edge`: a link is not a dictionary.
- `unknown_field`: a link has a field that is not `from`, `to`, `ref`, `amount` or `unit`.
- `bad_item`: an item id is missing or malformed, or `start` and `end` are the same.
- `bad_ref`: the evidence ref is missing or not `E` followed by a number.
- `bad_amount`: the amount is not an exact number, or it is negative.
- `bad_unit`: the unit is empty, too long or not printable.
- `bad_directed`, `bad_max_length`, `bad_limit`: out of range or the wrong type.
- `unknown_item`: `start`, `end` or an item in `expected` is not in the links.
- `missing_amount`: `flow_balance` needs an amount on every link.
- `mixed_units`: `flow_balance` needs one unit.
- `bad_expected`: `expected` is not a mapping of item ids to exact numbers.

# Court domain packs: proposed first acceptance slices

Status: design for review. No checker, case fixture, registry entry, tool,
or configuration is added or enabled by this document. The five roadmap
issues remain open. Each row is small enough to review independently. This
page applies the existing [science release-gate design](court-science-release-gates.md)
to concrete candidate inputs; it does not replace those gates.

## Candidate slices

All values below are invented development vectors, not case evidence.
They are not added to the [existing synthetic fixture runner](court-synthetic-science-fixtures.md)
and do not count toward the published-case requirement in
[#2000](https://github.com/ragleap/ragleap-core/issues/2000).

| Roadmap issue | Proposed first scope | Invented known-answer example | Abstain or flag |
| --- | --- | --- | --- |
| [#1983](https://github.com/ragleap/ragleap-core/issues/1983) Signal processing | Compare adjacent presentation timestamps from one declared media clock, without decoding media. | Ticks `[0, 40, 80, 160]`, time base `1/1000 s`, declared interval `40 ms`: deltas `[40, 40, 80] ms`; third interval differs from the declaration. | Abstain without a valid declared time base. Repeated or decreasing ticks are a separate consistency finding for this strictly increasing presentation-order profile. Do not infer missing frames, recording time, authenticity, or identity. |
| [#1984](https://github.com/ragleap/ragleap-core/issues/1984) Physical sciences | Check a supplied energy-accounting equality for a generic closed-system worksheet; no simulation or incident reconstruction. | Reported input `120 J`, reported outputs `45 J` and `65 J`: residual `10 J` under the declared system boundary. | Abstain for unknown units, a disputed boundary, or incomplete quantities. A residual does not establish a mechanism or a cause. |
| [#1985](https://github.com/ragleap/ragleap-core/issues/1985) Engineering | Add signed intervals for a generic ruler-and-spacer tolerance worksheet; normalize compatible length units using reviewed definitions. | `[9.9, 10.1] mm + [-0.2, 0.3] mm = [9.7, 10.4] mm`. | Reject reversed bounds and incompatible dimensions. Do not certify performance, fitness for use, or safety. |
| [#1986](https://github.com/ragleap/ragleap-core/issues/1986) Health records | Compare the order of two explicitly labeled administrative record timestamps; reuse the existing timeline checker where possible. | Invented entry timestamp `2020-01-02T10:00:00Z`, revision timestamp `2020-01-02T09:55:00Z`: revision is `300 s` earlier, which conflicts with the declared order. | Abstain for missing offsets or uncertain record semantics. Do not infer any clinical action, diagnosis, identity, or cause. |
| [#1987](https://github.com/ragleap/ragleap-core/issues/1987) Social sciences and accounting | Reconcile a complete set of supplied debit and credit amounts in one declared currency using integer minor units. | Debits `1200 + 300`, credits `1000 + 499`: residual `1` minor unit. | Abstain for mixed currencies or missing totals. An imbalance is not evidence of intent, misconduct, or identity. |

## Contract to agree before implementation

- Keep exact arithmetic or conservative intervals. Attach the ledger item
  identifiers and input locators, assumptions, and any reference-table
  version and citation. Do not consult a live reference or silently impute
  missing values. An output must replay against the same inputs.
- Distinguish an arithmetic result, an inconsistency in the supplied records,
  and an abstention. State what was and was not checked. A result supports no
  conclusion about a person, match, mechanism, or cause.
- Bound record and numeric sizes before calculation. Use typed input and
  standard-library arithmetic; no model output as a source of numbers,
  untrusted code execution, live data acquisition, or external side effects.
  Keep all five slices off by default.
- Reuse the existing interval, unit, timeline, and probability primitives
  where their contracts fit. Header inspection does not supply timebases
  or decoded media observations; see [media intake](court-media-intake.md).
  Use the [proof gates](court-proof.md) for any separate admission proposal.

## Gates before enabling or shipping

1. Obtain maintainer scope and sequencing review under
   [#1973](https://github.com/ragleap/ragleap-core/issues/1973). The safety
   gate and security review in
   [#1999](https://github.com/ragleap/ragleap-core/issues/1999) must precede
   shipping a science pack. Inert declarations are not runtime enforcement.
2. For media execution or sandbox integration, wait for the separate reviewer
   decision in [#1937](https://github.com/ragleap/ragleap-core/issues/1937);
   this proposal does not modify the sandbox or ask for execution.
3. Before any registry wiring or evidence admission, confirm the interfaces
   in [#1998](https://github.com/ragleap/ragleap-core/issues/1998) and the
   expert-signoff boundary in
   [#1996](https://github.com/ragleap/ragleap-core/issues/1996). This proposal
   does not authorize findings about cause, identification, or matches.
4. Select lawful, appropriately scoped public known-answer material with
   maintainer approval under
   [#2000](https://github.com/ragleap/ragleap-core/issues/2000); record source,
   version, expected answer and uncertainty, and publish failures as well as
   passes. For source-table inputs, record the actual reviewed table version
   and the specific entry used
   ([#1997](https://github.com/ragleap/ragleap-core/issues/1997)).
5. Review one checker at a time, including positive, negative, missing-data,
   and limit fixtures. Do not wire specialist execution, production
   intake, or verdicts into the first checker changes.

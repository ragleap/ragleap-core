# Specialty pack prerequisites (review draft)

This is not a release or a working pack. The following library functions are
not registered as checkers, do not call a model, and cannot admit claims.
They accept synthetic plain data only in the tests.

| Roadmap | Local slice | Before a pack can ship |
| --- | --- | --- |
| [#1992](https://github.com/ragleap/ragleap-core/issues/1992), language style | Review boundary only. Treat comparisons as similarity of texts, never identification. Abstain on short samples or unmatched reference domains. | Maintainer-approved reference and validation sets; held-out, measured error by length/domain; human approval before any identifying disclosure. |
| [#1993](https://github.com/ragleap/ragleap-core/issues/1993), accounting | Reconcile integer minor-unit totals with explicit sign and unit conventions. A discrepancy does not establish fraud. | Evidence-backed rows and scope, accepted statistical/graph checkers, false-positive measurement, human review. No fraud score or operational recommendations. |
| [#1994](https://github.com/ragleap/ragleap-core/issues/1994), public health | Compare supplied counts using exact descriptive proportions and ratios. No interval or study-quality judgment. | Approved statistical intervals and corrections, source/retraction provenance, data privacy review and human review. No clinical advice or operational pathogen models. |
| [#1995](https://github.com/ragleap/ragleap-core/issues/1995), archived incidents | Review boundary only. A qualified human can compare redacted statements with a final public report and record discrepancies, with explicit uncertainty. | Safety review and maintainer approval. Do not add operational hazard models, reconstruction parameters, instructions, or content usable to cause harm. |

Before enabling any checker, bind inputs to ledger citations and record source
table versions, exact assumptions, abstentions, and known-answer failures.
Where a ratio has no denominator or comparison base, show it as unavailable;
never turn missing data into a zero or a strong claim. Keep review results
private by default. Do not register a pack before the safety rules (#1999),
expert sign-off (#1996), and test-case approval (#2000/#1842) are in place.

Local test: `PYTHONPATH=tests:. python -m unittest test_court_pack_arithmetic`.

The accounting starter can also compare two small lists of supplied record IDs.
It rejects duplicate IDs on the same side, keeps unpaired IDs visible, and
reports exact differences without interpreting them. It does not authenticate
an invoice, infer that the lists cover the same period, or identify a person.

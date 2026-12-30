# Court case file and evidence ledger

Stage C1 of the AI court (see ai-court.md). Five tables in `db/schema.sql` and the functions in `core/court/ledger.py`. Nothing calls them yet except tests: there is no route, no setting and no dashboard page (those come with later stages), so a install that does not use the court is unchanged. The tables are created by the schema on every install and stay empty.

## Needs a schema block

On a server with an existing database, apply the block at the end of `db/schema.sql` (it starts with the comment "AI court, stage C1") before a release that contains this code. It is additive and idempotent, and it must come after the multi-tenant groundwork blocks because the new tables use `ragleap_tenant()`. The locator columns are added by:

```sql
ALTER TABLE court_evidence ADD COLUMN IF NOT EXISTS locator_bounds JSONB;
ALTER TABLE court_evidence ADD COLUMN IF NOT EXISTS locator_bounds_sha256 TEXT;
ALTER TABLE court_claim_evidence ADD COLUMN IF NOT EXISTS locator JSONB;
```

If row-level security was applied with `db/tenant_rls.sql`, apply that file again afterwards (it now also covers the five new tables).

## Tables

All five are tenant tables (a `tenant_id` column filled by the database, listed in the tenant inventory and in the row-level security files), so tenant export and erase include them without further code.

- `court_cases`: the question, the rules of proof, a token budget, the owner, and a status (`open`, `decided`, `closed`).
- `court_evidence`: one item per row, with its short id (`E1`, `E2`, ...), kind, source, reliability, the text, who added it, and the SHA-256 of the text. Optional typed-locator bounds and their SHA-256 are stored with the item.
- `court_claims`: what agents assert, with the agent, the role, the text and a status (`supported`, `unsupported`, `assumption`).
- `court_claim_evidence`: which evidence a claim cites and, when supplied, its checked typed locator.
- `court_verdicts`: one per case: the verdict, a summary, the votes, the dissent and the evidence it rests on.

Kinds: document, web, audio, image, video, record, other. Reliability: primary_record, official_report, reputable_report, forum, unknown.

## Rules the ledger enforces

- **Append only.** The application never updates or deletes evidence, claims, citations or verdicts. The only changes to a row are a case's status (to `closed` or `decided`). Erasing a tenant removes everything through the foreign keys.
- **A case with a verdict, or closed, is frozen:** no more evidence, claims or verdicts (`case_not_open`).
- **Evidence keeps its fingerprint.** `verify_integrity` recomputes the SHA-256 of the text and any admitted locator bounds, and lists items whose stored values no longer match.
- **Locators stay with their evidence.** Bounds are normalized to bounded JSON and stored on the evidence row. Claim locators are checked against those bounds before the claim and its citations are stored; an unavailable bound, malformed position, or out-of-range position refuses the whole claim. `list_claims` and `case_file` return the per-claim `evidence_locators` map.
- **A claim must cite evidence that exists in its own case.** A citation of an unknown id (or of an id from another case) refuses the whole claim (`unknown_evidence`) and uses up no number. A claim with no evidence is stored as `unsupported`; one marked as an assumption is stored as `assumption`. Neither can support a verdict. "Supported" means the claim cites evidence that exists; it does not mean the evidence proves the claim (see court-proof.md).
- **"No conclusion without evidence."** A verdict of `proven` or `likely` needs at least one supported claim and at least one cited evidence id; every cited id must exist. `not proven` and `cannot decide` need neither. Otherwise `verdict_needs_evidence`.
- **Tenants.** Every query names the tenant as well as relying on row-level security; another tenant's case is `not_found`.

## Functions

Every function returns a dict with `ok` and never raises; a database problem is `{"ok": false, "error": "database"}` without its message.

- `create_case(title, question, rules_of_proof="", token_budget=0, created_by="")`, `get_case`, `list_cases(limit=50)` (at most 500), `close_case`.
- `add_evidence(case_id, content, kind="document", source="", reliability="unknown", added_by="", locator_bounds=None)`: returns the short id and the hash. The same text twice in one case is refused with the id it already has (`duplicate_evidence`). Text up to 1000000 characters. Bounds are optional; use the typed shapes in court-locators.md.
- `list_evidence(case_id, include_content=False)`, `evidence_bounds(case_id, refs)` (admitted typed-locator geometry for those evidence refs), `evidence_texts(case_id, refs)` (what `tokens.build_context` takes), `verify_integrity(case_id)`.
- `add_claim(case_id, text, evidence_refs=(), agent="", role="", assumption=False, evidence_locators=None)`, `list_claims(case_id)`.
- `record_verdict(case_id, verdict, summary="", votes=(), dissent=(), evidence_refs=(), *, after_write=None)`: verdicts are `proven`, `likely`, `not proven`, `cannot decide`. `after_write` is a function that is called with the open cursor after the verdict is written, in the same transaction; if it raises or returns a dict that is not ok, the verdict is not saved (the verdict gate writes its proof log record this way).
- `case_file(case_id)`: the case, evidence (without text), claims and verdict, as plain data: what a human report is made from.

`add_claim` and `record_verdict` are called only by the proof gates (court-proof.md). Other code must use `admit_claim` and `admit_verdict`; a test fails if it does not.

Limits: title 200 characters; question, rules, claim and summary 5000; source 500; names 100; at most 200 ids in one call; token budget up to 10000000.

## What it does not do

It does not decide anything. It keeps the record honest: what was claimed, on what evidence, in what order, and that the evidence has not been changed since it was added.

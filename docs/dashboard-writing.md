# Writing and Sales tabs

Two tabs of the AI Office page for the writing, reporting and sales features. Each part works only when its own setting is on. When a part is off, the tab says which setting to turn on.

| Part | Setting | Tab | Who |
|---|---|---|---|
| Spell check | `SPELLCHECK_ENABLED=true` | Writing | operator and above |
| Report templates | `REPORT_TEMPLATES_ENABLED=true` | Writing | operator and above |
| Ad and social drafts | `AD_DRAFTS_ENABLED=true` | Writing | operator and above |
| Sales analysis | `SALES_ANALYSIS_ENABLED=true` | Sales | admin and above |

Restart the app after you change a setting.

## Writing tab

- **Spell check:** paste a text (up to 6000 characters) and press Check. The model only proposes changes. Each change is off until you press Accept (or Accept all). Apply works on the text that was checked and the changes you accepted, and shows the corrected text. Nothing is stored.
- **Report templates:** pick a template, fill the fields and get the outline. No file is made; an AI employee can build the file from the outline when the office file tool is on.
- **Ad and social drafts:** choose the platform and tone, say what you offer, add the facts the draft may use (one per line), and press Write drafts. Each draft shows its length against the limit and flags: too long, too many hashtags, a number that is not in your facts, a claim word that needs proof. Nothing is posted, stored or sent. The content calendar route is not on this page.
- **Content calendar:** type one post per line as `platform: label` (platforms: x, linkedin, instagram, facebook, google_search; up to 60 lines), give the first day (like 2026-12-14), switch on the weekdays you post (Mon, Wed and Fri start on) and the time of day, and press Make the calendar. The page lists one post per posting day for the next 120 days and names any that did not fit. No model is used and nothing is posted; you post by hand. It is off unless `AD_DRAFTS_ENABLED=true`.

## Sales tab

Pick a connected data source, a period (day to year), optional column names, and press Analyse. The page shows the total, orders, average, refunds, growth, a text chart, the top products and customers (customers are masked unless you switch it), the source row numbers and any notes. The numbers are worked out by code from the source rows; nothing is changed in the source.

## Limits

- The review panel (roles `researcher`, `critic`, `judge`, `panel_chair`) has a card on the Employees tab, not here. It shows which of the four roles are installed and, for an admin, an "Install the missing roles" button (a second click confirms) that calls `POST /review-panel/install`.
- Results are not saved on the page. Close the tab and they are gone.

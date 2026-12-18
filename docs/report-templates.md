# Report templates

Ready-made outlines for the Word, Excel and PowerPoint file tool. They are off by default.

This helps an operator start a common document without writing the outline by hand. A template builds no file and sends nothing. It returns an outline, and that outline is what you give to the file tool, which still needs the owner's approval like any other action.

## Switch it on

    REPORT_TEMPLATES_ENABLED=true

The file tool has its own switch (`OFFICE_FILES_ENABLED`, see office-files.md).

## Templates

- `sales-report` (Word): report title, summary, up to 12 period/amount lines (e.g. `2026-01 | 12.00`), notes; includes a locally generated chart and value table.
- `meeting-notes` (Word): title, date, attendees, decisions, action items.
- `weekly-status` (Word): week, done, next week, risks.
- `project-summary` (PowerPoint): project, goal, status, next steps.
- `table-starter` (Excel): sheet name and column names, separated by commas.

A field that takes several items takes one item per line. Empty sections are left out.

## Routes

- `GET /report-templates` lists the templates and their fields (any signed-in role).
- `POST /report-templates/ID/render` with the field values returns the finished outline. The operator role or above is needed. The `content` in the answer is what the file tool takes.

## Limits

- Up to 200 characters for a text field, 12 lines per list field and 200 characters per line.
- The finished outline must fit the file tool's limit of 3500 characters. If it does not, shorten the values.
- Plain text and bounded numeric sales charts. No links, no formulas: the file tool stores a cell that starts with `=`, `+`, `-` or `@` as text.

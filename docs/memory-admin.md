# Memory and skills management

A person can look at what the AI Employees have learned, search it, fix it, switch an entry off, review it, forget it, and take a copy out. It is off by default.

Skills and memory are the same table. A skill is a learned entry. The screens (a later change) show skills as the entries from learned sources.

## Switch it on

    MEMORY_ADMIN_ENABLED=true

Restart the app after you set it. Apply the latest `db/schema.sql` first (it only adds columns and one table; it can be applied twice). Without it the routes answer 503 with a fixed text, and everything else keeps working.

## What it does

| Route | Who | What |
|---|---|---|
| GET /memory | admin | List entries, newest first. Filters: q (plain text search), source (comma separated), tag, due, disabled, limit (max 100), offset. |
| GET /memory/review-due | admin | Entries whose last review (or creation) is older than their review days. |
| GET /memory/{memory_id} | admin | One entry with its full text and number of versions. |
| PATCH /memory/{memory_id} | admin | Change text, tags, importance, permanent, disabled or review_after_days. |
| GET /memory/{memory_id}/versions | admin | The saved older states. |
| POST /memory/{memory_id}/restore | admin | Make an older state current again. |
| POST /memory/{memory_id}/review | admin | Mark an entry as reviewed now. |
| DELETE /memory/{memory_id} | owner | Forget the entry for good. |
| POST /memory/prune | owner | Delete the listed entries that are due and not permanent. |
| GET /memory/export | owner | All entries as JSON with a sha256 over the content. |
| POST /memory/import | owner | Bring in an export (send it as the bundle field). Every entry arrives switched off. |

## What the code guarantees

- **Forget is real.** The row is deleted and its saved versions are deleted with it. The tests check the table, the list, the single view, the versions, the search the Employees use, the owner instructions and the export.
- **Edit keeps history.** A change of text, tags, importance or permanent first saves the old state. A new text is embedded again. If that fails, nothing changes.
- **Disabled is respected.** A disabled entry is not used to answer questions (semantic search, tag search, owner instructions). It stays in the list so a person can switch it on again.
- **Nothing is pruned by itself.** Prune deletes only the ids a person sends, only if they are due and not permanent.
- **Search text is literal.** The characters % and _ do not act as patterns.
- **Errors are fixed texts.** A database error never puts its text into a response.
- **Export has no embeddings.** The digest lets a person check a copy.
- **Import is all or nothing and nothing imported is active.** The format, the count and the sha256 must match, and one bad entry imports nothing (up to 200 entries and about 600 000 characters). Whatever the file says about source, permanent, disabled or tags with `source:` is ignored: every entry arrives as source `import`, switched off, not permanent, without the `owner_instruction` tag and without an embedding. A person reads an entry and switches it on; the embedding is made then (if that fails the entry stays off). An entry whose first 200 characters match one already imported is skipped. Text that steers prompts is a supply-chain risk, which is why nothing imported is used by itself.
- **The owner_instruction tag is reserved.** Text with that tag is obeyed always, so it cannot be added or removed through edit, restore or import. An admin can still read, edit and switch off an entry that has it.

## Limits

- The export is plain JSON and is not signed. The sha256 only shows that a copy was not changed by accident or by hand after it was made; anyone can make a new file with a matching sha256. This is why imports arrive switched off. A signature needs a secret and is a separate decision.
- The export holds up to 5000 entries.
- The review date is only a prompt for a person. The review days of existing entries are the values they already have (180 or 365).

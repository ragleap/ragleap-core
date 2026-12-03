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

## What the code guarantees

- **Forget is real.** The row is deleted and its saved versions are deleted with it. The tests check the table, the list, the single view, the versions, the search the Employees use, the owner instructions and the export.
- **Edit keeps history.** A change of text, tags, importance or permanent first saves the old state. A new text is embedded again. If that fails, nothing changes.
- **Disabled is respected.** A disabled entry is not used to answer questions (semantic search, tag search, owner instructions). It stays in the list so a person can switch it on again.
- **Nothing is pruned by itself.** Prune deletes only the ids a person sends, only if they are due and not permanent.
- **Search text is literal.** The characters % and _ do not act as patterns.
- **Errors are fixed texts.** A database error never puts its text into a response.
- **Export has no embeddings.** The digest lets a person check a copy.

## Limits

- There is no import and no screen yet.
- The export is plain JSON and is not signed. The digest only shows that a copy is unchanged.
- The export holds up to 5000 entries.
- The review date is only a prompt for a person. The review days of existing entries are the values they already have (180 or 365).

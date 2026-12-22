# Memory and skills for agents: layers and rules

Status: **design plus library, nothing calls it yet** (issue #2084 part 1, part of #2079). The library is `core/court/package_memory.py`. **This design needs a person's review before it counts as done.** It does not change `core/memory_admin.py`, the database or the dashboard.

## Three layers

| Layer | What it holds | Kept | Who writes |
|---|---|---|---|
| Case memory | the ledger and the proof log | per case, exact | the run |
| Organisation memory | reviewed facts, glossary, preferences, lessons (and skills) | per tenant, versioned | a person approves each entry |
| Working memory | short notes inside one package | in memory, until the package closes | the specialist |

Case memory already exists. The library covers organisation memory and skills (entries in the `organisation` and `skill` layers) and working notes.

## Rules, and where each is kept

| Rule | In code here | Needs more |
|---|---|---|
| Only entries approved by a person at the current version are used | yes: an edit makes a new version, and the old approval no longer counts | who counts as a person is the caller's check |
| Text from a document, a model or an import never becomes active by itself | yes: `admit` always returns a pending entry with no approval | the database must keep the same rule (`import_entries` already does) |
| No personal data about real people in shared memory | partly: an entry marked `personal` is refused and never selected | the code cannot find personal data itself; erase and export use the tenant data code |
| Tenant-private | yes: only the caller's tenant is selected | storage must be per tenant too |
| A package gets only what it needs | yes: matching tags and a token budget, in a fixed order | the tags come from the work package |
| The report lists the versions used | yes: `report` | printing it in the case report |
| The user can switch memory off | yes: `enabled=False` selects nothing | the setting and the page |
| See, edit, delete | not here | `core/memory_admin.py` does this today |
| Signed skills (#1820) | not here | signing is outside this part |

## What it does

Entries are data with no text: `id`, `tenant`, `layer`, `version`, `tokens`, `tags`, `state`, `source`, `approved_by`, `approved_version`, `personal`. The caller fetches the text of the chosen ids.

- `select(entries, tenant, need_tags, budget_tokens, enabled, layers)`: more matching tags first, then the smallest, then id. An entry that does not fit is skipped and a smaller one may still fit. The answer counts what was skipped and why.
- `admit`, `approve`, `edit`, `report` and `WorkingNotes` are described above.

## Limits

- Tags decide relevance; there is no meaning search. A wrongly tagged entry is missed or wrongly chosen.
- The token count is what the entry says it is.
- Approval is a name, not a login.
- Working notes are free text in memory, bounded, and not saved.
- Mapping to the `employee_memory` table is not done.

# Skills and Memory tabs

The AI Office page has two tabs for what the AI employees learned. They need the memory API (see `memory-admin.md`) and are off until it is on.

## Switch it on

    MEMORY_ADMIN_ENABLED=true

Restart the app after you set it. Until then the tabs show a short note that says how to switch it on. Both tabs are for admins and owners.

## Skills tab

Shows the entries from learned sources (what the employees learned from work, and what you added). A skill and a memory are the same store, so editing here changes the same entry you see in the Memory tab.

## Memory tab

Shows every entry. Both tabs have the same controls:

- **Search** the text, and the filters **All**, **Due for review** and **Switched off**.
- **Edit** the text, tags, importance and review days. Changing the text, tags or importance saves the old version first. A new text is embedded again; if that fails nothing changes.
- **Switch off** stops an entry being used to answer, without deleting it. **Switch on** brings it back.
- **History** lists older versions. **Restore** makes one current again and keeps the version it replaces.
- **Mark reviewed** clears the "review due" label for one review period.
- Owner only: **Forget** (two clicks) deletes the entry and its history for good. **Select for prune** on due entries that are not permanent, then **Delete selected** (two clicks). **Export** downloads a JSON copy with a sha256 over the content.

- Owner only: **Import a file** reads an export, sends it to the server, and shows the Switched off list. Every imported entry is off and says so. Read it, then **Switch on** if you trust it (switching on makes its embedding, which needs the embedding service).

Nothing is deleted by itself. An entry with the owner_instruction tag cannot get or lose that tag on this page.

## Limits

- Import accepts a file of up to 1 MB and up to 200 entries; the server checks the sha256 (see `memory-admin.md`).
- The page refresh pauses while an edit panel or a history list is open.
- A page shows 25 entries at a time.

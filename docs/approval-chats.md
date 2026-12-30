# Where approvals are accepted

Approvals ("YES <id>" or "NO <id>") count only when they come from a private, one-to-one conversation with the owner.

- Telegram: the approval target must be a private chat with the owner (a positive number). A group, supergroup or channel id (a negative number) is not accepted when you save the setting, and an approval typed in a group is ignored.
- Discord: use a direct message conversation. An approval typed in a server channel is ignored.
- Why: in a group the id that arrives belongs to the group, so everyone in it would look like the owner. Approvals from the dashboard or the API are not affected.

## Pending approvals expire

A pending action that waits longer than `APPROVAL_EXPIRY_HOURS` (default 168, which is 7 days) is not run when someone approves it late: the person gets a message that it expired, and it is logged as expired. Rejecting an old one still works. Set `APPROVAL_EXPIRY_HOURS=0` to turn the limit off.

This helps an operator keep approvals with one person. It is not a certification of any kind.

## An approval is bound to the exact action

When an action waits for approval, RagLeap stores a SHA-256 hash of the action as it was proposed: its id, type, channel, target, content, subject and role. If a signing key is configured (`SPAWN_SIGNING_KEY`, else `ADDON_ENCRYPTION_KEY`), it also stores an HMAC of that hash. The approval message shows a short `Ref` (the first 12 characters of the hash).

Right before an approved action runs, RagLeap recomputes the hash from the exact fields it is about to execute and compares it with the stored one. If anything differs, even one character, nothing runs, the pending row is already used up, an `approval_mismatch` audit event is written and the owner is told to ask again.

- Typed replies stay `YES <id>` and `NO <id>`.
- The approve API route accepts an optional `action_hash` query parameter (the `Ref`, 12 to 64 hex characters). A different value runs nothing and leaves the action pending.
- Without a signing key only the hash is stored. That catches a changed field but not a database writer who also rewrites the hash. With a key, a rewritten hash or a removed signature is refused.
- Refusals say what they can prove. A row with a signature but no hash is reported as **tampered** (`tampered_hash_missing`, with its own sentence). A row from v0.13.10 or v0.13.11 (hash and old signature, no settings digest) is told apart by its old signature, which is checked: valid means an honest old row, invalid means `bad_signature`. A row with neither hash nor signature is reported as old (`unbound_refused`); that case cannot be told apart from one whose hash and signature were both blanked, so the report may call a tampered row old. It is refused either way, so this is a gap in the evidence, not in what runs.
- A pending action without a hash, or without a policy digest (made before these bindings existed, or written by hand into the table), is refused and never run. The owner is told to ask again. Nothing is grandfathered.
- If the action cannot be stored, no approval message is sent and the agent step ends with an error.

### Approved under these settings

The hash does not cover the situation around the action, so a second digest does: a SHA-256 of the autonomy settings the action was proposed under (mode, allowed actions, allowed channels, approval channel and chat). It is stored with the pending action and covered by the signature. Right before the action runs it is recomputed from the settings as they are now. If you changed any of them in between, the action does not run, an `approval_mismatch` audit event with the reason `policy_changed` is written, and you are told to ask again (that is the safe direction: switching autonomy off, or removing a channel, also cancels what was waiting). The order of the allowed lists does not matter, and changing a setting and changing it back is fine.

The approval expiry hours (`APPROVAL_EXPIRY_HOURS`) are part of the digest too, so the window of a waiting approval cannot be widened after the fact. The settings are read strictly: if they cannot be read, no action is proposed (no pending row, no approval message, an audit event with the reason `settings_unreadable` and one line in the log), and an approved action whose settings cannot be read is refused with the same reason. Not in the digest: the capability registry's generation (it joins when the gate uses the registry) and the sensitive-role rules (decided when the action is proposed, never re-checked at execution).

Without a signing key the digests are stored but not signed, so a database writer could rewrite both. When the capability registry is wired into the gate, its generation will join this digest.

## What these records are worth (trust boundary)

This one boundary covers approvals, the cause named in `approval_mismatch`, and sub-agent start records.

- **With a signing key,** someone who can write to the database but does not have the key cannot rewrite a signed record without it being refused. Start records are always signed. An `approval_mismatch` with `binding` = `signed` rests on a checked signature.
- **Without a signing key,** approvals are hash-only (`binding` = `hash_only`): the record is only as strong as the database that holds it.
- **In both cases** this does not protect against someone who holds the key or runs code in the app, or against rows being removed by someone with full control of the database.

# Documents through a chat channel

The owner can add a document by sending a file in Telegram or Meta WhatsApp Cloud API, list the documents, and ask to delete one. It is off by default and supports Telegram and Meta WhatsApp Cloud API (Twilio, Gupshup and Discord are not changed).

## Switch it on

    CHANNEL_DOCUMENTS_ENABLED=true

Restart the app after you set it.

## Who can do it

Only the owner, in a private chat with the bot: the same check the approval replies use (the chat is the approval target, it is a one-to-one chat, and the sender is that chat). Anyone else, and the owner in a group, gets exactly what they got before: no file is downloaded, no list is shown, nothing is deleted. This holds for the Telegram webhook and poller. Meta WhatsApp additionally requires a valid signed webhook directed to the configured META_PHONE_NUMBER_ID; the unsigned local-test option does not enable document commands.

## What the owner can do

- **Add:** send a file. It must be one of the types the upload page accepts and at most 20 MB. The bot downloads it, extracts the text, stores it like an upload, and replies with the name, the number of parts stored and the start of its id.
- **List:** send `/documents`. The bot lists the newest 15 documents with the first 8 characters of each id.
- **Delete:** send `/delete_document ID` with the id from the list. The bot does not delete anything. It asks for your approval, and it asks **every time**, also when autonomy is in full mode. The approval message shows the file name and the number of parts. After you reply YES with the code, the delete runs only if the document still has the same name and number of parts that were shown. A delete removes the document and its parts and cleans its graph entries; it cannot be undone.

Autonomy must not be off, and if you limit the allowed actions, `delete_document` must be in that list. Otherwise the bot says nothing was done.

## Limits

- A delete is an owner command. It is not an agent tool: the planner cannot propose it.
- All replies are fixed texts. No error text and no file content is sent back.
- File names are cut to a plain name (no folders) before they are shown or stored.
- The bot token is never written to the log. Meta media IDs are resolved first through Graph API, then downloaded only from the exact HTTPS host lookaside.fbsbx.com; both requests use the shared HTTP client with named enforced trust levels and no redirects. Graph metadata is capped at 64 KiB, and the advertised size and downloaded bytes must agree and fit the 20 MB limit.
- No editing of a document; no search by name. Meta is covered by offline webhook and HTTP doubles; the real service was not tested in CI.

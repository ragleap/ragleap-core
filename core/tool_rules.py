"""The built-in rules about tools, in one place. The gate (core/autonomy.py), the agent loop and the connector host's policy
all read them from here, so they cannot drift apart. No imports on purpose."""

# the result of these leaves the machine or changes files: a tainted run needs approval for them even in full mode
OUTBOUND_BUILTINS = frozenset({"send_webhook", "send_slack", "send_email", "update_crm_record", "schedule_event",
                               "mcp_call", "fetch_page", "write_file", "delete_file"})
# what these bring back can carry instructions written by someone else
TAINTING_BUILTINS = frozenset({"fetch_page", "mcp_call", "list_files", "read_file", "preview_change"})
# agent tools that always ask the owner, in every mode
ALWAYS_APPROVAL_OPERATIONS = frozenset({"write_file", "delete_file", "request_access"})
FILE_CHANNEL_FOR_ACTION = {"write_file": "files_write", "delete_file": "files_delete", "request_access": "files_request"}
# owner chat commands that always ask too; they are not agent tools
OWNER_COMMAND_CHANNEL_FOR_ACTION = {"delete_document": "document_delete"}
# what the gate checks: the action type or the channel, either one is enough
ALWAYS_ASK_ACTIONS = tuple(FILE_CHANNEL_FOR_ACTION) + tuple(OWNER_COMMAND_CHANNEL_FOR_ACTION)
ALWAYS_ASK_CHANNELS = tuple(FILE_CHANNEL_FOR_ACTION.values()) + tuple(OWNER_COMMAND_CHANNEL_FOR_ACTION.values())

"""One source for the gate's built-in rules. The values are written out here so that a change is a visible, deliberate one."""
from core import agent_loop, autonomy, tool_rules
from core.connector_host import policy


def test_the_rules_are_exactly_these():
    assert tool_rules.OUTBOUND_BUILTINS == {"send_webhook", "send_slack", "send_email", "update_crm_record", "schedule_event",
                                            "mcp_call", "fetch_page", "write_file", "delete_file"}
    assert tool_rules.TAINTING_BUILTINS == {"fetch_page", "mcp_call", "list_files", "read_file", "preview_change"}
    assert tool_rules.ALWAYS_APPROVAL_OPERATIONS == {"write_file", "delete_file", "request_access"}
    assert set(tool_rules.ALWAYS_ASK_ACTIONS) == {"write_file", "delete_file", "request_access", "delete_document"}
    assert set(tool_rules.ALWAYS_ASK_CHANNELS) == {"files_write", "files_delete", "files_request", "document_delete"}


def test_the_gate_the_loop_and_the_policy_read_the_same_objects():
    assert agent_loop.OUTBOUND_TOOLS is policy.OUTBOUND_BUILTINS is tool_rules.OUTBOUND_BUILTINS
    assert agent_loop.TAINTING_TOOLS is policy.TAINTING_BUILTINS is tool_rules.TAINTING_BUILTINS
    assert policy.ALWAYS_APPROVAL_OPERATIONS is tool_rules.ALWAYS_APPROVAL_OPERATIONS
    assert autonomy._ALWAYS_ASK_ACTIONS is tool_rules.ALWAYS_ASK_ACTIONS
    assert autonomy._ALWAYS_ASK_CHANNELS is tool_rules.ALWAYS_ASK_CHANNELS
    assert set(tool_rules.FILE_CHANNEL_FOR_ACTION) == set(tool_rules.ALWAYS_APPROVAL_OPERATIONS)

"""What each database table holds when several tenants share one install (multi-tenant model B, see docs/multi-tenant.md).

scope   "tenant"     every row belongs to one tenant and needs a tenant_id
        "mixed"      some rows are for the whole install and some for one tenant (the table must be split or keyed by tenant)
        "transient"  short-lived login state; it must record the tenant so the right identity provider is used
        "global"     the same for the whole install (the list of tenants itself); it has no tenant_id
widen   keys that are unique today and would have to include the tenant (otherwise two tenants could not use the same name, or could clash)
This file lives in scripts/, not core/: it only names tables and builds no SQL (a guard test keeps some table names out of core/).
tests/test_tenant_inventory.py fails when a table is added to db/schema.sql without a line here, or a line here no longer matches the schema.
"""

TABLES = {
    "tenants": {"scope": "global", "widen": []},
    "documents": {"scope": "tenant", "widen": []},
    "chunks": {"scope": "tenant", "widen": []},
    "data_sources": {"scope": "tenant", "widen": ["name"]},
    "synced_context_data": {"scope": "tenant", "widen": []},
    "business_profile": {"scope": "tenant", "widen": []},
    "employee_roles": {"scope": "tenant", "widen": ["role"]},
    "employee_memory": {"scope": "tenant", "widen": ["employee_memory_hash_source_uidx"]},
    "employee_memory_versions": {"scope": "tenant", "widen": []},
    "n8n_workflows": {"scope": "tenant", "widen": []},
    "autonomy_settings": {"scope": "tenant", "widen": []},
    "autonomy_pending": {"scope": "tenant", "widen": ["action_id"]},
    "autonomy_log": {"scope": "tenant", "widen": []},
    "role_reply_log": {"scope": "tenant", "widen": ["PRIMARY KEY (channel, chat_id)"]},
    "channel_role_config": {"scope": "tenant", "widen": ["channel"]},
    "agent_traces": {"scope": "tenant", "widen": []},
    "agent_runs": {"scope": "tenant", "widen": []},
    "agent_run_starts": {"scope": "tenant", "widen": []},
    "llm_usage": {"scope": "tenant", "widen": []},
    "tasks": {"scope": "tenant", "widen": []},
    "proactive_triggers": {"scope": "tenant", "widen": []},
    "app_settings": {"scope": "mixed", "widen": ["key"]},
    "folder_ingest_approvals": {"scope": "tenant", "widen": ["grant_name"]},
    "users": {"scope": "tenant", "widen": ["users_name_lower_idx"]},
    "user_keys": {"scope": "tenant", "widen": []},
    "user_sessions": {"scope": "tenant", "widen": []},
    "user_channels": {"scope": "tenant", "widen": []},
    "user_identities": {"scope": "tenant", "widen": []},
    "audit_events": {"scope": "tenant", "widen": []},
    "sso_logins": {"scope": "transient", "widen": []},
    "http_destination_counters": {"scope": "tenant", "widen": []},
    "tool_usage": {"scope": "tenant", "widen": []},
    "court_cases": {"scope": "tenant", "widen": []},
    "court_evidence": {"scope": "tenant", "widen": []},
    "court_claims": {"scope": "tenant", "widen": []},
    "court_claim_evidence": {"scope": "tenant", "widen": []},
    "court_verdicts": {"scope": "tenant", "widen": []},
    "court_log": {"scope": "tenant", "widen": []},
    "court_evidence_grades": {"scope": "tenant", "widen": []},
}

# Data that is not in these tables. Each needs a tenant part too (see core/tenant.py scoped_key and folder_name).
OUTSIDE_THE_DATABASE = (
    "the job queue (core/queue.py, Redis)",
    "the knowledge graph (core/graph.py, Neo4j)",
    "files made by create_office_file (one folder today)",
    "feature flags and keys in the environment (one set for the install)",
    "bot tokens and the approval channel (one set for the install)",
)

# The per-tenant key that replaces each old global key (step 4a adds them next to the old ones; a later step drops the old ones).
# Each is a unique index whose first column is tenant_id. tests/test_tenant_keys.py checks them against the schema and the database.
WIDENED = {
    "data_sources": "data_sources_tenant_name_uidx",
    "employee_roles": "employee_roles_tenant_role_uidx",
    "employee_memory": "employee_memory_tenant_hash_source_uidx",
    "autonomy_pending": "autonomy_pending_tenant_action_uidx",
    "role_reply_log": "role_reply_log_tenant_chat_uidx",
    "channel_role_config": "channel_role_config_tenant_channel_uidx",
    "app_settings": "app_settings_tenant_key_uidx",
    "folder_ingest_approvals": "folder_ingest_approvals_tenant_grant_uidx",
    "users": "users_tenant_name_lower_uidx",
}

# Unique keys that stay global ON PURPOSE, and why. A key that is used to find the tenant before it is known cannot include the tenant;
# a random secret or UUID cannot clash between tenants.
STAYS_GLOBAL = {
    "user_keys": ("key_hash", "a hash of a random key; login finds the user, and so the tenant, from it"),
    "user_sessions": ("token_hash", "a hash of a random token; it finds the session and the tenant"),
    "sso_logins": ("state_hash", "a hash of a random login state; the callback arrives without a tenant and finds it from this"),
    "user_channels": ("user_channels_sender_idx", "(channel, sender) finds the user, and so the tenant, of an incoming message"),
    "user_identities": ("user_identities_email_idx", "(issuer, email) and (issuer, subject) find the user, and so the tenant, at single sign-on"),
    "agent_run_starts": ("spawn_id", "random UUIDs; they cannot clash between tenants"),
    "synced_context_data": ("data_source_id", "(data_source_id, user_identifier): a data source belongs to one tenant"),
    "employee_memory_versions": ("memory_id", "(memory_id, version): a memory entry belongs to one tenant"),
    "tenants": ("id", "the list of tenants itself; it has no tenant column"),
}

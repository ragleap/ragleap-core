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
    "agent_run_starts": {"scope": "tenant", "widen": ["run_id"]},
    "llm_usage": {"scope": "tenant", "widen": []},
    "tasks": {"scope": "tenant", "widen": []},
    "proactive_triggers": {"scope": "tenant", "widen": []},
    "app_settings": {"scope": "mixed", "widen": ["key"]},
    "folder_ingest_approvals": {"scope": "tenant", "widen": ["grant_name"]},
    "users": {"scope": "tenant", "widen": ["users_name_lower_idx"]},
    "user_keys": {"scope": "tenant", "widen": []},
    "user_sessions": {"scope": "tenant", "widen": []},
    "user_channels": {"scope": "tenant", "widen": ["user_channels_sender_idx"]},
    "user_identities": {"scope": "tenant", "widen": ["user_identities_email_idx", "user_identities_subject_idx"]},
    "audit_events": {"scope": "tenant", "widen": []},
    "sso_logins": {"scope": "transient", "widen": ["state_hash"]},
}

# Data that is not in these tables. Each needs a tenant part too (see core/tenant.py scoped_key and folder_name).
OUTSIDE_THE_DATABASE = (
    "the job queue (core/queue.py, Redis)",
    "the knowledge graph (core/graph.py, Neo4j)",
    "files made by create_office_file (one folder today)",
    "feature flags and keys in the environment (one set for the install)",
    "bot tokens and the approval channel (one set for the install)",
)

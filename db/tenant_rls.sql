-- Row-level security for multi-tenant use (docs/multi-tenant.md). OPT-IN: this file is NOT part of db/schema.sql and nothing applies it by itself.
-- Run it as the table owner (a superuser or the owner role) AFTER db/schema.sql, and run it again after every schema update that adds a table
-- (tests/test_tenant_rls.py fails if the list below and scripts/tenant_inventory.py differ). It is safe to run twice.
-- db/tenant_rls_off.sql undoes it.
--
-- Do not apply it to a production install until ALL of these are in place (see docs/multi-tenant.md):
--   * the application connects as ragleap_app (below), not as the owner or a superuser: superusers, roles with BYPASSRLS and (without
--     FORCE) the table owner skip row-level security completely, and the standard Postgres image makes the configured user a superuser;
--   * login finds the user and the tenant without a tenant being set (a later step); until then a request cannot log in under strict mode;
--   * the backup role and both backup commands use ragleap_backup (pg_dump fails on tables with policies for any other role);
--   * threads, the scheduler and the queue carry the tenant (a later step).
--
-- What it does:
--   0. ragleap_auth (no login, BYPASSRLS, can only read users, user_keys and user_channels) owns ragleap_auth_key(), the function that finds a person and the
--      tenant from a key hash before any tenant is known; ragleap_app may only execute it;
--   1. creates the roles ragleap_app (no superuser, no BYPASSRLS, cannot create anything, no login until the operator gives it a password:
--      ALTER ROLE ragleap_app LOGIN PASSWORD '...') and ragleap_backup (BYPASSRLS, read only);
--   2. gives ragleap_app read and write on the tables and read only on tenants;
--   3. makes ragleap_app strict: every session of that role refuses rows that have no tenant (ragleap_tenant() raises);
--   4. turns on and FORCES row-level security on every tenant table, with one policy: a row is visible and writable only when its
--      tenant_id is the tenant of the connection.
-- Limit: this protects against code that forgets a tenant filter. It does not protect against someone who can run any SQL as ragleap_app:
-- that role can change its own app.tenant setting.
-- Not covered: changing the embedding size (core/vector_dims.py runs ALTER TABLE) needs the owner role, not ragleap_app.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ragleap_app') THEN
        CREATE ROLE ragleap_app NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ragleap_auth') THEN
        CREATE ROLE ragleap_auth NOLOGIN NOSUPERUSER BYPASSRLS NOCREATEDB NOCREATEROLE;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ragleap_backup') THEN
        CREATE ROLE ragleap_backup NOLOGIN NOSUPERUSER BYPASSRLS NOCREATEDB NOCREATEROLE;
    END IF;
END
$$;
ALTER ROLE ragleap_app NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
ALTER ROLE ragleap_backup NOSUPERUSER BYPASSRLS NOCREATEDB NOCREATEROLE;
ALTER ROLE ragleap_auth NOSUPERUSER BYPASSRLS NOCREATEDB NOCREATEROLE;

GRANT USAGE ON SCHEMA public TO ragleap_auth;
GRANT SELECT ON users, user_keys, user_channels TO ragleap_auth;
ALTER FUNCTION ragleap_auth_key(text) OWNER TO ragleap_auth;
REVOKE ALL ON FUNCTION ragleap_auth_key(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ragleap_auth_key(text) TO ragleap_app;
-- The same for an incoming chat message (the tenant of the linked person); needs the schema block "step 5b" first.
ALTER FUNCTION ragleap_channel_sender(text, text) OWNER TO ragleap_auth;
REVOKE ALL ON FUNCTION ragleap_channel_sender(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ragleap_channel_sender(text, text) TO ragleap_app;

-- The operator creates and suspends tenants through two functions that write the tenants table and nothing else (schema block "step 8").
GRANT EXECUTE ON FUNCTION ragleap_tenant_create(text, text), ragleap_tenant_set_status(text, text), ragleap_tenant_delete(text) TO ragleap_app;

REVOKE CREATE ON SCHEMA public FROM ragleap_app;
GRANT USAGE ON SCHEMA public TO ragleap_app, ragleap_backup;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO ragleap_app;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON tenants FROM ragleap_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO ragleap_app;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO ragleap_backup;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO ragleap_backup;
GRANT pg_read_all_data TO ragleap_backup;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ragleap_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO ragleap_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO ragleap_backup;

ALTER ROLE ragleap_app SET app.tenant_strict = 'on';

ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON documents;
CREATE POLICY ragleap_tenant_isolation ON documents FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON chunks;
CREATE POLICY ragleap_tenant_isolation ON chunks FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE data_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE data_sources FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON data_sources;
CREATE POLICY ragleap_tenant_isolation ON data_sources FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE synced_context_data ENABLE ROW LEVEL SECURITY;
ALTER TABLE synced_context_data FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON synced_context_data;
CREATE POLICY ragleap_tenant_isolation ON synced_context_data FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE business_profile ENABLE ROW LEVEL SECURITY;
ALTER TABLE business_profile FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON business_profile;
CREATE POLICY ragleap_tenant_isolation ON business_profile FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE employee_roles ENABLE ROW LEVEL SECURITY;
ALTER TABLE employee_roles FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON employee_roles;
CREATE POLICY ragleap_tenant_isolation ON employee_roles FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE employee_memory ENABLE ROW LEVEL SECURITY;
ALTER TABLE employee_memory FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON employee_memory;
CREATE POLICY ragleap_tenant_isolation ON employee_memory FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE employee_memory_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE employee_memory_versions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON employee_memory_versions;
CREATE POLICY ragleap_tenant_isolation ON employee_memory_versions FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE n8n_workflows ENABLE ROW LEVEL SECURITY;
ALTER TABLE n8n_workflows FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON n8n_workflows;
CREATE POLICY ragleap_tenant_isolation ON n8n_workflows FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE autonomy_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE autonomy_settings FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON autonomy_settings;
CREATE POLICY ragleap_tenant_isolation ON autonomy_settings FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE autonomy_pending ENABLE ROW LEVEL SECURITY;
ALTER TABLE autonomy_pending FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON autonomy_pending;
CREATE POLICY ragleap_tenant_isolation ON autonomy_pending FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE autonomy_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE autonomy_log FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON autonomy_log;
CREATE POLICY ragleap_tenant_isolation ON autonomy_log FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE role_reply_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE role_reply_log FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON role_reply_log;
CREATE POLICY ragleap_tenant_isolation ON role_reply_log FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE channel_role_config ENABLE ROW LEVEL SECURITY;
ALTER TABLE channel_role_config FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON channel_role_config;
CREATE POLICY ragleap_tenant_isolation ON channel_role_config FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE agent_traces ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_traces FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON agent_traces;
CREATE POLICY ragleap_tenant_isolation ON agent_traces FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE agent_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_runs FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON agent_runs;
CREATE POLICY ragleap_tenant_isolation ON agent_runs FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE agent_run_starts ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_run_starts FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON agent_run_starts;
CREATE POLICY ragleap_tenant_isolation ON agent_run_starts FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE llm_usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE llm_usage FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON llm_usage;
CREATE POLICY ragleap_tenant_isolation ON llm_usage FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE tasks FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON tasks;
CREATE POLICY ragleap_tenant_isolation ON tasks FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE proactive_triggers ENABLE ROW LEVEL SECURITY;
ALTER TABLE proactive_triggers FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON proactive_triggers;
CREATE POLICY ragleap_tenant_isolation ON proactive_triggers FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE app_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE app_settings FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON app_settings;
CREATE POLICY ragleap_tenant_isolation ON app_settings FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE folder_ingest_approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE folder_ingest_approvals FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON folder_ingest_approvals;
CREATE POLICY ragleap_tenant_isolation ON folder_ingest_approvals FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE users FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON users;
CREATE POLICY ragleap_tenant_isolation ON users FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE user_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_keys FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON user_keys;
CREATE POLICY ragleap_tenant_isolation ON user_keys FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE user_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_sessions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON user_sessions;
CREATE POLICY ragleap_tenant_isolation ON user_sessions FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE user_channels ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_channels FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON user_channels;
CREATE POLICY ragleap_tenant_isolation ON user_channels FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE user_identities ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_identities FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON user_identities;
CREATE POLICY ragleap_tenant_isolation ON user_identities FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON audit_events;
CREATE POLICY ragleap_tenant_isolation ON audit_events FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE sso_logins ENABLE ROW LEVEL SECURITY;
ALTER TABLE sso_logins FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON sso_logins;
CREATE POLICY ragleap_tenant_isolation ON sso_logins FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE http_destination_counters ENABLE ROW LEVEL SECURITY;
ALTER TABLE http_destination_counters FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON http_destination_counters;
CREATE POLICY ragleap_tenant_isolation ON http_destination_counters FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());

ALTER TABLE tool_usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE tool_usage FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON tool_usage;
CREATE POLICY ragleap_tenant_isolation ON tool_usage FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE court_cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE court_cases FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON court_cases;
CREATE POLICY ragleap_tenant_isolation ON court_cases FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE court_evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE court_evidence FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON court_evidence;
CREATE POLICY ragleap_tenant_isolation ON court_evidence FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE court_claims ENABLE ROW LEVEL SECURITY;
ALTER TABLE court_claims FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON court_claims;
CREATE POLICY ragleap_tenant_isolation ON court_claims FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE court_claim_evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE court_claim_evidence FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON court_claim_evidence;
CREATE POLICY ragleap_tenant_isolation ON court_claim_evidence FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE court_verdicts ENABLE ROW LEVEL SECURITY;
ALTER TABLE court_verdicts FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON court_verdicts;
CREATE POLICY ragleap_tenant_isolation ON court_verdicts FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE court_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE court_log FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON court_log;
CREATE POLICY ragleap_tenant_isolation ON court_log FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());
ALTER TABLE court_evidence_grades ENABLE ROW LEVEL SECURITY;
ALTER TABLE court_evidence_grades FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ragleap_tenant_isolation ON court_evidence_grades;
CREATE POLICY ragleap_tenant_isolation ON court_evidence_grades FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());

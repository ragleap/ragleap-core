-- RagLeap Core database schema
-- Requires the pgvector extension (bundled in the pgvector/pgvector Docker image)

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    filename TEXT NOT NULL,
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chunks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    document_name TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    text TEXT NOT NULL,
    token_count INTEGER,
    embedding vector(3072),
    detected_language TEXT,
    language_confidence REAL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- pgvector's HNSW index has a hard 2000-dimension limit for standard `vector`,
-- but Gemini's gemini-embedding-001 produces 3072-dim vectors. We cast to
-- halfvec(3072) (half-precision, pgvector >= 0.7.0) to build the index within
-- that limit, matching the same workaround used in RagLeap's production schema.
CREATE INDEX IF NOT EXISTS chunks_embedding_idx
    ON chunks USING hnsw ((embedding::halfvec(3072)) halfvec_cosine_ops);

-- Full-text search support for hybrid (dense + sparse) retrieval.
-- Generated column stays in sync automatically on insert/update.
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS text_search_vector tsvector
    GENERATED ALWAYS AS (to_tsvector('english', text)) STORED;

CREATE INDEX IF NOT EXISTS chunks_text_search_idx
    ON chunks USING GIN (text_search_vector);

-- Integrations: external data sources (databases, CRMs, SaaS APIs) that can
-- sync per-user context into RAG responses. Single-tenant — no workspace scoping.
CREATE TABLE IF NOT EXISTS data_sources (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL UNIQUE,
    source_type TEXT NOT NULL,

    -- Connection details (encrypted at the application layer via Fernet
    -- before being written here — never store plaintext credentials)
    connection_string TEXT,
    api_endpoint TEXT,
    api_key TEXT,
    api_headers JSONB DEFAULT '{}',

    -- Query configuration
    query_template TEXT,
    field_mappings JSONB DEFAULT '{}',
    user_identifier_field TEXT NOT NULL DEFAULT 'user_id',
    documents_table_name TEXT NOT NULL DEFAULT 'documents',

    -- Sync configuration
    sync_interval_minutes INTEGER NOT NULL DEFAULT 360,
    last_sync_at TIMESTAMPTZ,
    last_sync_status TEXT NOT NULL DEFAULT 'pending',
    last_sync_error TEXT,
    last_sync_record_count INTEGER NOT NULL DEFAULT 0,

    is_active BOOLEAN NOT NULL DEFAULT true,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Customer/user context synced from external data sources, used to
-- personalize RAG responses.
CREATE TABLE IF NOT EXISTS synced_context_data (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    data_source_id UUID NOT NULL REFERENCES data_sources(id) ON DELETE CASCADE,
    user_identifier TEXT NOT NULL,
    context_data JSONB NOT NULL DEFAULT '{}',
    synced_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_updated TIMESTAMPTZ NOT NULL DEFAULT now(),
    source_updated_at TIMESTAMPTZ,
    UNIQUE (data_source_id, user_identifier)
);

CREATE INDEX IF NOT EXISTS synced_context_data_lookup_idx
    ON synced_context_data (data_source_id, user_identifier);


CREATE TABLE IF NOT EXISTS business_profile (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_name         TEXT NOT NULL DEFAULT '',
    industry              TEXT NOT NULL DEFAULT '',
    description           TEXT NOT NULL DEFAULT '',
    products_services     TEXT NOT NULL DEFAULT '',
    target_customers      TEXT NOT NULL DEFAULT '',
    working_hours         TEXT NOT NULL DEFAULT '',
    location              TEXT NOT NULL DEFAULT '',
    tone_preference       TEXT NOT NULL DEFAULT 'friendly',
    primary_language      TEXT NOT NULL DEFAULT 'en',
    additional_languages  JSONB NOT NULL DEFAULT '[]',
    owner_instructions    TEXT NOT NULL DEFAULT '',
    auto_learned_profile  TEXT NOT NULL DEFAULT '',
    skill_version         INTEGER NOT NULL DEFAULT 0,
    is_profile_complete   BOOLEAN NOT NULL DEFAULT false,
    last_learned_at       TIMESTAMPTZ,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS employee_roles (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    role             TEXT NOT NULL UNIQUE,
    display_name     TEXT NOT NULL DEFAULT '',
    is_active        BOOLEAN NOT NULL DEFAULT true,
    channels         JSONB NOT NULL DEFAULT '[]',
    skill_tags       JSONB NOT NULL DEFAULT '[]',
    personality      TEXT NOT NULL DEFAULT '',
    skills_summary   TEXT NOT NULL DEFAULT '',
    last_learned_at  TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS employee_memory (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    text_content       TEXT NOT NULL,
    summary            TEXT NOT NULL DEFAULT '',
    tags               JSONB NOT NULL DEFAULT '[]',
    importance         REAL NOT NULL DEFAULT 0.7,
    source             TEXT NOT NULL DEFAULT 'interaction',
    permanent          BOOLEAN NOT NULL DEFAULT false,
    review_after_days  INTEGER NOT NULL DEFAULT 180,
    content_hash       TEXT NOT NULL,
    embedding          vector(3072),
    token_count        INTEGER NOT NULL DEFAULT 0,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Copies of document text that earlier learning runs stored outside the documents are removed (both can be rebuilt by learning).
UPDATE business_profile SET auto_learned_profile = '' WHERE auto_learned_profile LIKE '%FROM UPLOADED DOCUMENTS:%';
DELETE FROM employee_memory WHERE source = 'auto_learn' AND text_content LIKE '%FROM UPLOADED DOCUMENTS:%';
UPDATE business_profile SET auto_learned_profile = '' WHERE auto_learned_profile LIKE '%RECENTLY LEARNED:%';
DELETE FROM employee_memory WHERE source = 'auto_learn' AND text_content LIKE '%RECENTLY LEARNED:%';

CREATE INDEX IF NOT EXISTS employee_memory_embedding_idx
    ON employee_memory USING hnsw ((embedding::halfvec(3072)) halfvec_cosine_ops);
CREATE INDEX IF NOT EXISTS employee_memory_tags_idx
    ON employee_memory USING GIN (tags);
CREATE INDEX IF NOT EXISTS employee_memory_hash_idx
    ON employee_memory (content_hash, source);
-- UNIQUE index required by write_learned_skill()'s
-- INSERT ... ON CONFLICT (content_hash, source) DO NOTHING clause.
-- This existed live on the VPS but was missing here (schema drift,
-- same failure mode PR #267's SENSITIVE_DOMAIN_ROLES had) - discovered
-- when seed_default_memory_seeds() failed on a fresh CI database with
-- "no unique or exclusion constraint matching the ON CONFLICT
-- specification" despite working fine against the live (already-
-- patched) VPS database.
CREATE UNIQUE INDEX IF NOT EXISTS employee_memory_hash_source_uidx
    ON employee_memory (content_hash, source);

-- n8n workflow automation. Single-tenant — no workspace scoping.
-- Fires a webhook after the AI replies on a matching channel; caller
-- (channel adapter) supplies channel/message/ai_reply, this module never
-- raises — a broken workflow config should never break the main chat flow.
CREATE TABLE IF NOT EXISTS n8n_workflows (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    webhook_url TEXT NOT NULL,
    channels    JSONB NOT NULL DEFAULT '[]',
    is_active   BOOLEAN NOT NULL DEFAULT false,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS n8n_workflows_active_idx
    ON n8n_workflows (is_active);

-- Autonomous Loop settings — single-tenant port of production's
-- api/autonomy_engine.py. One row (singleton, no workspace FK).
CREATE TABLE IF NOT EXISTS autonomy_settings (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    mode              TEXT NOT NULL DEFAULT 'off',
    channels          JSONB NOT NULL DEFAULT '[]',
    actions           JSONB NOT NULL DEFAULT '[]',
    approval_channel  TEXT NOT NULL DEFAULT 'telegram',
    approval_target   TEXT NOT NULL DEFAULT '',
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Pending actions awaiting owner approval in "semi" mode.
CREATE TABLE IF NOT EXISTS autonomy_pending (
    action_id     TEXT PRIMARY KEY,
    action_type   TEXT NOT NULL,
    channel       TEXT NOT NULL,
    target        TEXT NOT NULL,
    content       TEXT NOT NULL,
    subject       TEXT NOT NULL DEFAULT '',
    role          TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- P1-A: the hash (and signature, when a signing key is set) of the action as it was proposed, checked again right before it runs.
ALTER TABLE autonomy_pending ADD COLUMN IF NOT EXISTS action_hash TEXT;
ALTER TABLE autonomy_pending ADD COLUMN IF NOT EXISTS action_sig TEXT;
-- P1-D: the digest of the autonomy settings the action was proposed under (signed with the hash, compared again before it runs).
ALTER TABLE autonomy_pending ADD COLUMN IF NOT EXISTS policy_hash TEXT;
-- The tool's rule hash at the proposal. Deliberately unsigned: it is believed only when policy_hash (which is signed) can be
-- recomposed from it, and is used only to name the cause of a refusal (core/autonomy.mismatch_cause). Do not sign or drop it.
ALTER TABLE autonomy_pending ADD COLUMN IF NOT EXISTS rules_hash TEXT;

-- Bounded audit log of every autonomous action (executed, rejected, or errored).
CREATE TABLE IF NOT EXISTS autonomy_log (
    id           BIGSERIAL PRIMARY KEY,
    action_type  TEXT NOT NULL,
    channel      TEXT NOT NULL,
    target       TEXT NOT NULL,
    content      TEXT NOT NULL,
    result       TEXT NOT NULL,
    approved     BOOLEAN NOT NULL DEFAULT true,
    role         TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS autonomy_log_created_idx
    ON autonomy_log (created_at DESC);

-- Tracks the most recent role-based reply per (channel, chat_id), so
-- an owner can send a quick feedback command (thumbs up/down,
-- "helpful"/"not helpful") that gets attributed to the correct
-- memory entries via core.employees.learning.record_role_memory_outcome().
-- Without this table there is no real success/failure signal available
-- in the channels -- see core/employees/feedback.py.
CREATE TABLE IF NOT EXISTS role_reply_log (
    channel          TEXT NOT NULL,
    chat_id          TEXT NOT NULL,
    role_memory_ids  JSONB NOT NULL DEFAULT '[]',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (channel, chat_id)
);

-- Owner-configured default AI Employee role per channel (e.g. telegram ->
-- manager, whatsapp -> support). Falls back to 'support' when unset. See
-- core/employees/channel_roles.py for the routing logic that uses this.
CREATE TABLE IF NOT EXISTS channel_role_config (
    channel     TEXT PRIMARY KEY,
    role        TEXT NOT NULL DEFAULT 'support',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- CSV connector content storage — no persistent disk volume exists in
-- docker-compose.yml, so CSV content lives in Postgres like everything
-- else in Core, rather than on the container filesystem.
ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS csv_content TEXT;
ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS csv_filename TEXT;

-- Item #2 of the 9-pattern agentic-architecture build: a real per-request
-- trace record for the blocking chat pipeline (core.chat.ask()). Scoped
-- narrow on purpose, same as the Tool Registry's first entry -- ask_stream()
-- is NOT traced here (see core/observability.py's module docstring for
-- why), and this is a flat record per request, not a formal span/tree
-- layer. Also strengthens the audit story for the still-open compliance
-- questions on the 7 sensitive-domain roles (see ROADMAP.md).
CREATE TABLE IF NOT EXISTS agent_traces (
    id                  BIGSERIAL PRIMARY KEY,
    role                TEXT,
    query               TEXT NOT NULL,
    detected_language   TEXT,
    chunks_retrieved    INTEGER,
    chunks_sent         INTEGER,
    provider_used       TEXT,
    fallback_used       BOOLEAN NOT NULL DEFAULT false,
    prompt_tokens       INTEGER,
    completion_tokens   INTEGER,
    total_tokens        INTEGER,
    latency_ms          INTEGER,
    error               TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS agent_traces_created_idx
    ON agent_traces (created_at DESC);

-- Item #3 of the 9-pattern agentic-architecture build (self-correction/
-- reflection): flags when a sensitive-domain role's answer was checked
-- against retrieved context and found to contain an unsupported claim.
-- NULL means either the check wasn't run (role not in
-- SENSITIVE_DOMAIN_ROLES) or the answer was found grounded. See
-- core/generation.py's GenerationService.check_grounding().
ALTER TABLE agent_traces ADD COLUMN IF NOT EXISTS reflection_concern TEXT;
ALTER TABLE agent_traces ADD COLUMN IF NOT EXISTS reasoning TEXT;

-- Usage ledger for per-role / global budgets (core/budget.py). One row per LLM call.
-- estimated = true when the provider reported no token counts (e.g. Ollama) and the
-- numbers are ~4 characters per token from the prompt and reply text.
CREATE TABLE IF NOT EXISTS llm_usage (
    id                BIGSERIAL PRIMARY KEY,
    role              TEXT,
    provider          TEXT,
    model             TEXT,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens      INTEGER NOT NULL DEFAULT 0,
    estimated         BOOLEAN NOT NULL DEFAULT false,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS llm_usage_created_idx ON llm_usage (created_at DESC);
CREATE INDEX IF NOT EXISTS llm_usage_role_created_idx ON llm_usage (role, created_at DESC);

-- Task tickets: a lightweight work-tracking system AI employees (via the
-- action planner) and the owner (via the API) can create, assign, and
-- update. Mirrors n8n_workflows' single-tenant, plain-SQL style.
CREATE TABLE IF NOT EXISTS tasks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'in_progress', 'blocked', 'done', 'cancelled')),
    priority TEXT NOT NULL DEFAULT 'normal'
        CHECK (priority IN ('low', 'normal', 'high', 'urgent')),
    assigned_role TEXT,
    creator TEXT NOT NULL DEFAULT 'owner',
    parent_task_id UUID REFERENCES tasks(id) ON DELETE SET NULL,
    due_date TIMESTAMPTZ,
    result TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS tasks_status_idx ON tasks (status);
CREATE INDEX IF NOT EXISTS tasks_assigned_role_idx ON tasks (assigned_role);

-- Proactive triggers: scheduled check-ins where an AI Employee runs a
-- prompt on an interval and the result is delivered to the owner via the
-- same approval gate as every other action (off/semi/full all apply).
CREATE TABLE IF NOT EXISTS proactive_triggers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    prompt TEXT NOT NULL,
    schedule_minutes INTEGER NOT NULL CHECK (schedule_minutes >= 5),
    is_active BOOLEAN NOT NULL DEFAULT true,
    last_run_at TIMESTAMPTZ,
    next_run_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS proactive_triggers_due_idx
    ON proactive_triggers (next_run_at) WHERE is_active;

-- Act-observe agent loop runs (opt-in: AGENT_LOOP_ENABLED). A run that needs owner
-- approval is saved here and resumed when the pending action is approved or rejected.
CREATE TABLE IF NOT EXISTS agent_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    role TEXT,
    query TEXT NOT NULL,
    context_answer TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'waiting_approval', 'done', 'failed', 'rejected', 'budget', 'cancelled')),
    steps JSONB NOT NULL DEFAULT '[]'::jsonb,
    tainted BOOLEAN NOT NULL DEFAULT false,
    pending_action_id TEXT,
    summary TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS agent_runs_pending_idx ON agent_runs (pending_action_id) WHERE pending_action_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS agent_runs_created_idx ON agent_runs (created_at DESC);
CREATE INDEX IF NOT EXISTS agent_runs_created_id_idx ON agent_runs (created_at DESC, id DESC);

-- A run can have child runs (sub-agents) and can be cancelled. Existing rows become top-level runs (depth 0).
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS parent_id UUID;
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS depth INTEGER NOT NULL DEFAULT 0;
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS cancel_requested BOOLEAN NOT NULL DEFAULT false;
-- #2339: the last approved action recorded as having run on this cancelled run. One conditional UPDATE flips it,
-- which is what makes the action_executed_on_cancelled_run audit event exactly-once across the execution and
-- cancel paths (the pending row is deleted at claim time, so the marker cannot live there).
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS cancel_overlap_action_id TEXT;
-- #2339 review: how the run's last pending action finally ended (done/error/unknown ran or may have run;
-- not_run/rejected/expired/refused never ran). A missing pending row alone does not prove execution, so the
-- cancel path reads this disposition before reporting an overlap.
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS last_resolved_action_id TEXT;
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS last_resolved_effect TEXT;
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS tokens_used INTEGER NOT NULL DEFAULT 0;
-- P1-B: a parent's reserved/used child tokens and number of children started, and a child's own reservation (all changed only by
-- single conditional UPDATE statements in core/subagents.py).
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS reserved_tokens INTEGER NOT NULL DEFAULT 0;
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS spawned INTEGER NOT NULL DEFAULT 0;
-- The start record of a sub-agent, written once when the gate allowed it and never updated (spawn_sig is an HMAC).
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS spawn_id UUID;
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS spawn_forced BOOLEAN;
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS spawn_sig TEXT;
-- The start record of a sub-agent, in its own APPEND-ONLY table (v0.13.8). The three spawn_* columns on agent_runs above are no
-- longer used (kept: the schema is additive only). A row is written once with its child run and is never updated or deleted:
-- triggers refuse UPDATE, DELETE and TRUNCATE. There is no foreign key and no cascade, so deleting a run (retention) leaves it.
CREATE TABLE IF NOT EXISTS agent_run_starts (
    spawn_id   UUID PRIMARY KEY,
    run_id     UUID NOT NULL UNIQUE,
    parent_id  UUID NOT NULL,
    role       TEXT,
    depth      INTEGER NOT NULL,
    forced     BOOLEAN NOT NULL,
    key_id     TEXT NOT NULL,
    sig        TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE agent_run_starts ADD COLUMN IF NOT EXISTS tools_hash TEXT;
-- P1-F: a digest of the child's role and instruction text, and the taint it started with (both signed in the start record).
ALTER TABLE agent_run_starts ADD COLUMN IF NOT EXISTS task_hash TEXT;
ALTER TABLE agent_run_starts ADD COLUMN IF NOT EXISTS tainted BOOLEAN;
-- The digest of the built-in rule set when the child started (signed in the start record; empty for older records).
ALTER TABLE agent_run_starts ADD COLUMN IF NOT EXISTS rules_hash TEXT;
CREATE OR REPLACE FUNCTION agent_run_starts_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'agent_run_starts is append-only: % is refused', TG_OP;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS agent_run_starts_no_update_delete ON agent_run_starts;
CREATE TRIGGER agent_run_starts_no_update_delete BEFORE UPDATE OR DELETE ON agent_run_starts
    FOR EACH ROW EXECUTE FUNCTION agent_run_starts_append_only();
DROP TRIGGER IF EXISTS agent_run_starts_no_truncate ON agent_run_starts;
CREATE TRIGGER agent_run_starts_no_truncate BEFORE TRUNCATE ON agent_run_starts
    FOR EACH STATEMENT EXECUTE FUNCTION agent_run_starts_append_only();
CREATE INDEX IF NOT EXISTS agent_runs_parent_idx ON agent_runs (parent_id) WHERE parent_id IS NOT NULL;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'agent_runs_status_check'
               AND pg_get_constraintdef(oid) NOT LIKE '%cancelled%') THEN
        ALTER TABLE agent_runs DROP CONSTRAINT agent_runs_status_check;
        ALTER TABLE agent_runs ADD CONSTRAINT agent_runs_status_check
            CHECK (status IN ('running', 'waiting_approval', 'done', 'failed', 'rejected', 'budget', 'cancelled'));
    END IF;
END
$$;

-- Cron-style schedules for proactive triggers: a trigger has EITHER schedule_minutes (every N
-- minutes) OR cron (5-field crontab evaluated in `timezone`), never both.
ALTER TABLE proactive_triggers ADD COLUMN IF NOT EXISTS cron TEXT;
ALTER TABLE proactive_triggers ADD COLUMN IF NOT EXISTS timezone TEXT NOT NULL DEFAULT 'UTC';
ALTER TABLE proactive_triggers ALTER COLUMN schedule_minutes DROP NOT NULL;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'proactive_triggers_one_schedule') THEN
        ALTER TABLE proactive_triggers ADD CONSTRAINT proactive_triggers_one_schedule
            CHECK ((schedule_minutes IS NOT NULL) <> (cron IS NOT NULL));
    END IF;
END
$$;

-- Dashboard-editable settings (a dashboard value wins over .env). Secret values are Fernet-encrypted.
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    is_secret BOOLEAN NOT NULL DEFAULT false,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Folder ingest (core/folder_ingest.py): documents that came from a folder the owner granted for knowledge, and the
-- owner's approval of the first sync of each grant. Existing installs apply this file again (it is idempotent).
ALTER TABLE documents ADD COLUMN IF NOT EXISTS source_grant TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS source_path TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS source_hash TEXT;
CREATE INDEX IF NOT EXISTS documents_source_idx ON documents (source_grant, source_path);
CREATE TABLE IF NOT EXISTS folder_ingest_approvals (
    grant_name TEXT PRIMARY KEY,
    approved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    approved_files INTEGER
);

-- People and personal keys (core/users.py, core/permissions.py). The shared RAGLEAP_API_KEY still works and counts as
-- the owner. A key is shown once; only its sha256 hash is stored. org_id is empty today (reserved for multi-tenant).
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id UUID,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('viewer', 'operator', 'admin', 'owner')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS users_name_lower_idx ON users (lower(name));
CREATE TABLE IF NOT EXISTS user_keys (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key_hash TEXT NOT NULL UNIQUE,
    key_prefix TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ
);

-- Who decided and who did what (core/autonomy.py, core/audit.py). Names are copied into the rows so the history stays
-- readable after a person is removed. decided_kind is user, bootstrap (the shared key), open, or channel.
ALTER TABLE autonomy_log ADD COLUMN IF NOT EXISTS decided_by TEXT;
ALTER TABLE autonomy_log ADD COLUMN IF NOT EXISTS decided_by_role TEXT;
ALTER TABLE autonomy_log ADD COLUMN IF NOT EXISTS decided_by_user UUID;
ALTER TABLE autonomy_log ADD COLUMN IF NOT EXISTS decided_kind TEXT;
CREATE TABLE IF NOT EXISTS audit_events (
    id BIGSERIAL PRIMARY KEY,
    at TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor_name TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    actor_user UUID,
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    status INTEGER NOT NULL,
    request_id TEXT
);
ALTER TABLE audit_events ADD COLUMN IF NOT EXISTS request_id TEXT;
CREATE INDEX IF NOT EXISTS audit_events_at_idx ON audit_events (at DESC);

-- Linked chats (core/users.py, core/autonomy.py). A person's chat id on Telegram, WhatsApp or Discord, so a YES or NO
-- reply from that chat is recorded under the person's name. One chat belongs to one person.
CREATE TABLE IF NOT EXISTS user_channels (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    channel TEXT NOT NULL CHECK (channel IN ('telegram', 'whatsapp', 'discord')),
    sender TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS user_channels_sender_idx ON user_channels (channel, sender);

-- Single sign-on (core/sso.py). Who may sign in with OpenID Connect, their sessions, and one-time pending sign-ins.
CREATE TABLE IF NOT EXISTS user_identities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    issuer TEXT NOT NULL,
    subject TEXT,
    email TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS user_identities_email_idx ON user_identities (issuer, email);
CREATE UNIQUE INDEX IF NOT EXISTS user_identities_subject_idx ON user_identities (issuer, subject) WHERE subject IS NOT NULL;
CREATE TABLE IF NOT EXISTS user_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS user_sessions_user_idx ON user_sessions (user_id);
CREATE TABLE IF NOT EXISTS sso_logins (
    state_hash TEXT PRIMARY KEY,
    nonce TEXT NOT NULL,
    verifier TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);

-- Memory and skills management (#734, #735): disable, review, edit history. Additive and idempotent.
ALTER TABLE employee_memory ADD COLUMN IF NOT EXISTS disabled BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE employee_memory ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ;
ALTER TABLE employee_memory ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ;
CREATE TABLE IF NOT EXISTS employee_memory_versions (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    memory_id   UUID NOT NULL REFERENCES employee_memory(id) ON DELETE CASCADE,
    version     INTEGER NOT NULL,
    text_content TEXT NOT NULL,
    tags        JSONB NOT NULL DEFAULT '[]',
    importance  REAL NOT NULL DEFAULT 0.7,
    permanent   BOOLEAN NOT NULL DEFAULT false,
    reason      TEXT NOT NULL DEFAULT '',
    edited_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (memory_id, version)
);

-- Multi-tenant groundwork, stage 2 (docs/multi-tenant.md). Additive and idempotent; a single-tenant install behaves exactly as before.
-- ragleap_tenant() is the tenant of the current database connection. The app sets it with set_config('app.tenant', ...) only when
-- MULTI_TENANT_ENABLED is on; otherwise it is "default". Every row is stamped with it by the column default, so existing INSERTs need no change.
-- Adding a column with a stable default does not rewrite a table, and every existing row becomes "default".
-- With app.tenant_strict = 'on' a connection that has no tenant is refused instead of falling back to "default" (fail closed).
CREATE OR REPLACE FUNCTION ragleap_tenant() RETURNS text LANGUAGE plpgsql STABLE AS $$
DECLARE
    t text := NULLIF(current_setting('app.tenant', true), '');
BEGIN
    IF t IS NULL THEN
        IF current_setting('app.tenant_strict', true) = 'on' THEN
            RAISE USING ERRCODE = 'invalid_parameter_value', MESSAGE = 'No tenant is set for this connection.';
        END IF;
        RETURN 'default';
    END IF;
    RETURN t;
END
$$;

CREATE TABLE IF NOT EXISTS tenants (
    id         TEXT PRIMARY KEY CHECK (id ~ '^[a-z0-9][a-z0-9-]{0,62}$' AND id !~ '-$'),
    name       TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO tenants (id, name) VALUES ('default', 'Default') ON CONFLICT (id) DO NOTHING;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE synced_context_data ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE business_profile ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE employee_roles ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE employee_memory ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE employee_memory_versions ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE n8n_workflows ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE autonomy_settings ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE autonomy_pending ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE autonomy_log ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE role_reply_log ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE channel_role_config ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE agent_traces ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE agent_run_starts ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE proactive_triggers ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE app_settings ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE folder_ingest_approvals ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE users ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE user_keys ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE user_sessions ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE user_channels ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE user_identities ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE audit_events ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE sso_logins ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();

-- Multi-tenant stage 3, step 4a: unique keys that belong to one tenant (docs/multi-tenant.md). Additive and idempotent.
-- The new per-tenant keys are created NEXT TO the old global ones, so the code that is running keeps working while this block is applied
-- before a deploy. The old keys are dropped in a later step, after the release that uses the new ones is live (until then a second tenant
-- still clashes with the first; tests/test_tenant_rls.py keeps a strict expected failure for that).
-- Keys that stay global on purpose (they find the tenant, or are random secrets or UUIDs) are listed in scripts/tenant_inventory.py.
CREATE UNIQUE INDEX IF NOT EXISTS data_sources_tenant_name_uidx ON data_sources (tenant_id, name);
CREATE UNIQUE INDEX IF NOT EXISTS employee_roles_tenant_role_uidx ON employee_roles (tenant_id, role);
CREATE UNIQUE INDEX IF NOT EXISTS employee_memory_tenant_hash_source_uidx ON employee_memory (tenant_id, content_hash, source);
CREATE UNIQUE INDEX IF NOT EXISTS autonomy_pending_tenant_action_uidx ON autonomy_pending (tenant_id, action_id);
CREATE UNIQUE INDEX IF NOT EXISTS role_reply_log_tenant_chat_uidx ON role_reply_log (tenant_id, channel, chat_id);
CREATE UNIQUE INDEX IF NOT EXISTS channel_role_config_tenant_channel_uidx ON channel_role_config (tenant_id, channel);
CREATE UNIQUE INDEX IF NOT EXISTS app_settings_tenant_key_uidx ON app_settings (tenant_id, key);
CREATE UNIQUE INDEX IF NOT EXISTS folder_ingest_approvals_tenant_grant_uidx ON folder_ingest_approvals (tenant_id, grant_name);
CREATE UNIQUE INDEX IF NOT EXISTS users_tenant_name_lower_uidx ON users (tenant_id, lower(name));

-- Multi-tenant login, step 5 (docs/multi-tenant.md). A personal key is looked up BEFORE the tenant is known, so this one function finds the
-- person and the tenant from the key hash. It returns only what login needs. With db/tenant_rls.sql applied it is owned by ragleap_auth (a
-- role that skips row-level security) and ragleap_app may only execute it; without it, it simply runs as its creator. The application calls
-- it only when MULTI_TENANT_ENABLED is on.
CREATE OR REPLACE FUNCTION ragleap_auth_key(p_hash text)
RETURNS TABLE (user_id uuid, user_name text, user_role text, key_id uuid, user_tenant text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT u.id, u.name, u.role, k.id, u.tenant_id
      FROM user_keys k JOIN users u ON u.id = k.user_id
     WHERE k.key_hash = p_hash AND k.revoked_at IS NULL AND u.status = 'active'
$$;
REVOKE ALL ON FUNCTION ragleap_auth_key(text) FROM PUBLIC;

-- Multi-tenant stage 3, step 5b: a chat message arrives before the tenant is known. This finds the active person linked to the chat and
-- the tenant of that person, the way ragleap_auth_key() does for a key. It returns only what the message needs. With db/tenant_rls.sql
-- applied it is owned by ragleap_auth (which may also read user_channels) and ragleap_app may only execute it. The application calls it
-- only when MULTI_TENANT_ENABLED is on.
CREATE OR REPLACE FUNCTION ragleap_channel_sender(p_channel text, p_sender text)
RETURNS TABLE (user_id uuid, user_name text, user_role text, user_tenant text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT u.id, u.name, u.role, u.tenant_id
      FROM user_channels c JOIN users u ON u.id = c.user_id
     WHERE c.channel = p_channel AND c.sender = p_sender AND u.status = 'active'
$$;
REVOKE ALL ON FUNCTION ragleap_channel_sender(text, text) FROM PUBLIC;

-- Multi-tenant stage 3, step 8: the operator creates and suspends tenants through the application. The application role may not write the
-- tenants table (db/tenant_rls.sql), so these two functions do exactly that and nothing else; ragleap_app may only execute them.
-- They are used only when MULTI_TENANT_ENABLED is on, and only by the default tenant's owner (core/tenants.py).
CREATE OR REPLACE FUNCTION ragleap_tenant_create(p_id text, p_name text) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH ins AS (INSERT INTO tenants (id, name) VALUES (p_id, left(COALESCE(p_name, ''), 200)) ON CONFLICT (id) DO NOTHING RETURNING 1)
    SELECT EXISTS (SELECT 1 FROM ins)
$$;
CREATE OR REPLACE FUNCTION ragleap_tenant_set_status(p_id text, p_status text) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH upd AS (UPDATE tenants SET status = p_status
                  WHERE id = p_id AND id <> 'default' AND p_status IN ('active', 'suspended') RETURNING 1)
    SELECT EXISTS (SELECT 1 FROM upd)
$$;
REVOKE ALL ON FUNCTION ragleap_tenant_create(text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION ragleap_tenant_set_status(text, text) FROM PUBLIC;

-- Multi-tenant stage 3, step 9: erasing a tenant ends by removing its row from `tenants`. ragleap_app may not delete that table, so this
-- function does it, and only for a suspended tenant that is not `default` (core/tenant_data.py runs it after every other step succeeded).
CREATE OR REPLACE FUNCTION ragleap_tenant_delete(p_id text) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH del AS (DELETE FROM tenants WHERE id = p_id AND id <> 'default' AND status = 'suspended' RETURNING 1)
    SELECT EXISTS (SELECT 1 FROM del)
$$;
REVOKE ALL ON FUNCTION ragleap_tenant_delete(text) FROM PUBLIC;

-- Shared HTTP client counters (Boardy's review of #1711 / #1715): every private destination and every refusal, per tenant, caller,
-- host, reason and trust level. Durable (the counters survive a restart) and tenant-keyed. Additive; apply AFTER ragleap_tenant()
-- exists (the tenant groundwork block above). core/http_client.py keeps at most 500 rows per tenant ("(other)" beyond that).
CREATE TABLE IF NOT EXISTS http_destination_counters (
    id BIGSERIAL PRIMARY KEY,
    caller TEXT NOT NULL,
    host TEXT NOT NULL,
    reason TEXT NOT NULL,
    trust TEXT NOT NULL,
    count BIGINT NOT NULL DEFAULT 1,
    first_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE http_destination_counters ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
CREATE UNIQUE INDEX IF NOT EXISTS http_destination_counters_key_uidx ON http_destination_counters (tenant_id, caller, host, reason, trust);
-- Owner's statement that a REST data source returns everything in one answer (the connector otherwise fails when the API signals more pages).
ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS single_page BOOLEAN NOT NULL DEFAULT false;

-- AI court, stage C1 (docs/ai-court.md): the case file and the evidence ledger. Additive and idempotent. Apply AFTER ragleap_tenant() exists
-- (the multi-tenant groundwork block above). Evidence and claims are never updated or deleted by the application (a case is frozen once decided);
-- only erasing a tenant removes them, through the foreign keys. Nothing reads these tables unless the court code is used.
CREATE TABLE IF NOT EXISTS court_cases (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    question TEXT NOT NULL,
    rules_of_proof TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'decided', 'closed')),
    token_budget INTEGER NOT NULL DEFAULT 0 CHECK (token_budget >= 0),
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE court_cases ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
CREATE TABLE IF NOT EXISTS court_evidence (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES court_cases(id) ON DELETE CASCADE,
    ref TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'document' CHECK (kind IN ('document', 'web', 'audio', 'image', 'video', 'record', 'other')),
    source TEXT NOT NULL DEFAULT '',
    content_sha256 TEXT NOT NULL,
    reliability TEXT NOT NULL DEFAULT 'unknown' CHECK (reliability IN ('primary_record', 'official_report', 'reputable_report', 'forum', 'unknown')),
    content TEXT NOT NULL DEFAULT '',
    added_by TEXT NOT NULL DEFAULT '',
    added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (case_id, ref)
);
ALTER TABLE court_evidence ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE court_evidence ADD COLUMN IF NOT EXISTS locator_bounds JSONB;
ALTER TABLE court_evidence ADD COLUMN IF NOT EXISTS locator_bounds_sha256 TEXT;
CREATE TABLE IF NOT EXISTS court_claims (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES court_cases(id) ON DELETE CASCADE,
    ref TEXT NOT NULL,
    agent TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('supported', 'unsupported', 'assumption')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (case_id, ref)
);
ALTER TABLE court_claims ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
CREATE TABLE IF NOT EXISTS court_claim_evidence (
    claim_id UUID NOT NULL REFERENCES court_claims(id) ON DELETE CASCADE,
    evidence_id UUID NOT NULL REFERENCES court_evidence(id) ON DELETE CASCADE,
    PRIMARY KEY (claim_id, evidence_id)
);
ALTER TABLE court_claim_evidence ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
ALTER TABLE court_claim_evidence ADD COLUMN IF NOT EXISTS locator JSONB;
CREATE TABLE IF NOT EXISTS court_verdicts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL UNIQUE REFERENCES court_cases(id) ON DELETE CASCADE,
    verdict TEXT NOT NULL CHECK (verdict IN ('proven', 'likely', 'not proven', 'cannot decide')),
    summary TEXT NOT NULL DEFAULT '',
    votes JSONB NOT NULL DEFAULT '[]'::jsonb,
    dissent JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_refs JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE court_verdicts ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
CREATE INDEX IF NOT EXISTS court_evidence_case_idx ON court_evidence (case_id);
CREATE INDEX IF NOT EXISTS court_claims_case_idx ON court_claims (case_id);
CREATE INDEX IF NOT EXISTS court_claim_evidence_evidence_idx ON court_claim_evidence (evidence_id);

-- AI court, stage C1b (docs/court-prooflog.md): the proof log, a hash chain of what happened in a case. Additive and idempotent. Apply AFTER the court tables above.
-- Records are only added by the application; erasing a tenant removes them through the foreign key. Nothing reads this table unless the court code is used.
CREATE TABLE IF NOT EXISTS court_log (
    id BIGSERIAL PRIMARY KEY,
    case_id UUID NOT NULL REFERENCES court_cases(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL CHECK (seq >= 1),
    prev_digest TEXT NOT NULL,
    digest TEXT NOT NULL,
    kind TEXT NOT NULL,
    agent TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL DEFAULT '{}',
    tokens INTEGER NOT NULL DEFAULT 0 CHECK (tokens >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (case_id, seq)
);
ALTER TABLE court_log ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();

-- AI court, stage C1c (docs/court-hypotheses.md): the grades of evidence items. Additive and idempotent. Apply AFTER the court tables and the proof log above.
-- One row for each time an item is graded; the grade of an item is its newest row, and an item with no row is not graded. Rows are only added by the
-- application, each in the transaction that writes its proof log record (log_seq); erasing a tenant removes them through the foreign keys.
CREATE TABLE IF NOT EXISTS court_evidence_grades (
    id BIGSERIAL PRIMARY KEY,
    case_id UUID NOT NULL REFERENCES court_cases(id) ON DELETE CASCADE,
    evidence_id UUID NOT NULL REFERENCES court_evidence(id) ON DELETE CASCADE,
    source_reliability TEXT NOT NULL CHECK (source_reliability IN ('A', 'B', 'C', 'D', 'E', 'F')),
    information_credibility SMALLINT NOT NULL CHECK (information_credibility BETWEEN 1 AND 6),
    graded_by_kind TEXT NOT NULL CHECK (graded_by_kind IN ('person', 'rule')),
    graded_by TEXT NOT NULL CHECK (graded_by <> ''),
    log_seq INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (case_id, log_seq),
    FOREIGN KEY (case_id, log_seq) REFERENCES court_log (case_id, seq) ON DELETE CASCADE
);
ALTER TABLE court_evidence_grades ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
CREATE INDEX IF NOT EXISTS court_evidence_grades_evidence_idx ON court_evidence_grades (evidence_id, id DESC);

-- Tool call limits: one row per counter (per run or per day, per tool). Additive; apply AFTER ragleap_tenant() exists.
CREATE TABLE IF NOT EXISTS tool_usage (
    id BIGSERIAL PRIMARY KEY,
    counter_key TEXT NOT NULL,
    value BIGINT NOT NULL DEFAULT 0 CHECK (value >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE tool_usage ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();
CREATE UNIQUE INDEX IF NOT EXISTS tool_usage_key_uidx ON tool_usage (tenant_id, counter_key);

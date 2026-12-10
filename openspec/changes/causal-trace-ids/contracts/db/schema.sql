-- causal-trace-ids — database contract (design D3, D7, D9, D12).
--
-- This is the interface wp-db implements as
-- agent-coordinator/database/migrations/047_causal_trace.sql and that
-- wp-coordinator-core / wp-coordinator-records code against with a stub database.
-- Column names, types, function names and parameter lists here are binding;
-- function bodies are illustrative.

-- 1. audit_log: the causal spine -------------------------------------------------

ALTER TABLE audit_log
    ADD COLUMN IF NOT EXISTS action_id          UUID    DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS correlation_id     UUID    DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS causation_id       UUID    DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS hop                INTEGER DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS on_behalf_of       JSONB   DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS attribution_source TEXT    DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS trace_origin       JSONB   DEFAULT NULL;

-- Nullable on purpose: rows written before the change, and no backfill.
-- action_id is NOT unique: one action may write several audit entries (D2).

ALTER TABLE audit_log
    ADD CONSTRAINT audit_log_on_behalf_of_nonempty
    CHECK (on_behalf_of IS NULL
           OR (jsonb_typeof(on_behalf_of) = 'array' AND jsonb_array_length(on_behalf_of) >= 1))
    NOT VALID;
ALTER TABLE audit_log VALIDATE CONSTRAINT audit_log_on_behalf_of_nonempty;

ALTER TABLE audit_log
    ADD CONSTRAINT audit_log_hop_matches_cause
    CHECK (hop IS NULL
           OR (causation_id IS NULL AND hop = 0)
           OR (causation_id IS NOT NULL AND hop >= 1))
    NOT VALID;
ALTER TABLE audit_log VALIDATE CONSTRAINT audit_log_hop_matches_cause;

CREATE INDEX IF NOT EXISTS idx_audit_log_action_id      ON audit_log (action_id)      WHERE action_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_audit_log_correlation_id ON audit_log (correlation_id, created_at) WHERE correlation_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_audit_log_causation_id   ON audit_log (causation_id)   WHERE causation_id IS NOT NULL;

-- 2. approval_queue and handoff_documents: self-describing records ---------------

ALTER TABLE approval_queue
    ADD COLUMN IF NOT EXISTS trace          JSONB DEFAULT NULL,   -- ActionTrace of the submitting action
    ADD COLUMN IF NOT EXISTS decision_trace JSONB DEFAULT NULL;   -- ActionTrace of the deciding action

ALTER TABLE handoff_documents
    ADD COLUMN IF NOT EXISTS trace JSONB DEFAULT NULL;            -- ActionTrace of the writing action

-- Each with CHECK (<col> IS NULL OR jsonb_typeof(<col>) = 'object').

-- 3. Handoff RPCs: one overload each (the migration 034 pattern) ------------------

DROP FUNCTION IF EXISTS write_handoff(TEXT, TEXT, TEXT, JSONB, JSONB, JSONB, JSONB, JSONB, JSONB);
DROP FUNCTION IF EXISTS read_handoff(TEXT, INTEGER, BOOLEAN);

-- write_handoff(p_agent_name TEXT, p_session_id TEXT DEFAULT NULL, p_summary TEXT DEFAULT NULL,
--               p_completed_work JSONB DEFAULT '[]', p_in_progress JSONB DEFAULT '[]',
--               p_decisions JSONB DEFAULT '[]', p_next_steps JSONB DEFAULT '[]',
--               p_relevant_files JSONB DEFAULT '[]', p_supervisor_record JSONB DEFAULT NULL,
--               p_trace JSONB DEFAULT NULL) RETURNS JSONB
--   -> {"success": bool, "handoff_id": uuid} | {"success": false, "error": text}
--
-- read_handoff(p_agent_name TEXT DEFAULT NULL, p_limit INT DEFAULT 1,
--              p_supervisor_only BOOLEAN DEFAULT FALSE) RETURNS JSONB
--   -> {"handoffs": [{..., "supervisor_record": ..., "trace": ..., "created_at": ...}]}
--   (same three parameters; dropped and recreated because the projection gains "trace")

-- 4. Chain query -------------------------------------------------------------------

-- get_causal_chain(p_action_id UUID, p_max_depth INT DEFAULT 64)
--   RETURNS TABLE (
--     depth              INT,          -- 0 for the queried action
--     action_id          UUID,
--     causation_id       UUID,
--     correlation_id     UUID,
--     hop                INT,
--     on_behalf_of       JSONB,
--     attribution_source TEXT,
--     trace_origin       JSONB,
--     agent_id           TEXT,
--     first_seen         TIMESTAMPTZ,
--     operations         JSONB,        -- up to 20 of {entry_id, operation, success, created_at}
--     operations_truncated BOOLEAN,
--     is_cycle           BOOLEAN       -- true on the row where a repeated action_id was reached
--   )
-- Recursive CTE over audit_log grouped by action_id, following causation_id, with a
-- visited-array cycle check and the depth bound. STABLE. Returns zero rows for an
-- unknown action_id.
-- The function walks audit_log only. A phase-record action supplied on a handoff write is
-- in audit_log because the coordinator logs a 'trace.action_recorded' entry under it
-- (design D17); the function does not read handoff_documents.trace or approval_queue.trace.

-- 5. Events ------------------------------------------------------------------------

-- coordinator_notify(channel TEXT, event_type TEXT, entity_id TEXT, agent_id TEXT,
--                    summary TEXT DEFAULT '', change_id TEXT DEFAULT NULL,
--                    context JSONB DEFAULT '{}'::jsonb) RETURNS VOID
--
-- SAME seven parameters as migration 025: replaced with CREATE OR REPLACE, never
-- overloaded. New behavior of the body:
--   v_trace := COALESCE(context -> 'trace',
--                       NULLIF(current_setting('app.trace', true), '')::jsonb);
--   IF v_trace IS NOT NULL THEN
--       v_trace := v_trace || jsonb_build_object('event_id', gen_random_uuid());
--   END IF;
--   payload gains top-level key 'trace' = v_trace (JSON null when absent);
--   'context' is emitted as (context - 'trace').
--
-- 'app.trace' is set by the coordinator's database client with
--   SELECT set_config('app.trace', $1, true)      -- true = transaction-local
-- to a JSON object of {correlation_id, causation_id, hop, on_behalf_of, attribution_source},
-- where causation_id is the action_id of the operation performing the write.

-- 6. Down migration (paired, commented in the migration file) ----------------------
-- Restore the 025 coordinator_notify body and the 034 handoff RPCs; drop
-- get_causal_chain; drop the indexes, constraints and columns added above.

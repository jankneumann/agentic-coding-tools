-- 047: session board — handles and per-session status on agent_sessions.
--
-- add-coordinator-message-board (design D1-D4). Adds the board columns, the
-- unique index on live handles, and recreates register_agent_session with the
-- argument DiscoveryService.register already passes (p_delegated_from) plus
-- the board fields. Until now every registration through the service failed
-- with "function register_agent_session(... p_delegated_from ...) does not
-- exist", because the function from 003 never gained that argument.
--
-- Re-runnable: ADD COLUMN IF NOT EXISTS, DROP CONSTRAINT IF EXISTS before
-- ADD CONSTRAINT, CREATE ... IF NOT EXISTS, DROP FUNCTION IF EXISTS.
--
-- There are no down migrations in this repo. To undo by hand:
--   DROP FUNCTION IF EXISTS register_agent_session(TEXT, TEXT, TEXT, TEXT[], TEXT, TEXT,
--       TEXT, TEXT[], TEXT, TEXT, TEXT, TEXT, INTEGER, INTEGER, TEXT, TEXT, JSONB);
--   DROP INDEX IF EXISTS agent_sessions_board_idx;
--   DROP INDEX IF EXISTS agent_sessions_live_handle_key;
--   ALTER TABLE agent_sessions
--       DROP COLUMN IF EXISTS handle, DROP COLUMN IF EXISTS project,
--       DROP COLUMN IF EXISTS change_id, DROP COLUMN IF EXISTS phase,
--       DROP COLUMN IF EXISTS phase_source, DROP COLUMN IF EXISTS tasks_done,
--       DROP COLUMN IF EXISTS tasks_total, DROP COLUMN IF EXISTS work_package,
--       DROP COLUMN IF EXISTS status_message, DROP COLUMN IF EXISTS needs_human,
--       DROP COLUMN IF EXISTS last_event, DROP COLUMN IF EXISTS last_report_at,
--       DROP COLUMN IF EXISTS delivery_mode;
--   then recreate the five-argument register_agent_session from 003.

BEGIN;

ALTER TABLE agent_sessions
    ADD COLUMN IF NOT EXISTS handle TEXT,
    ADD COLUMN IF NOT EXISTS project TEXT,
    ADD COLUMN IF NOT EXISTS change_id TEXT,
    ADD COLUMN IF NOT EXISTS phase TEXT,
    ADD COLUMN IF NOT EXISTS phase_source TEXT,
    ADD COLUMN IF NOT EXISTS tasks_done INTEGER,
    ADD COLUMN IF NOT EXISTS tasks_total INTEGER,
    ADD COLUMN IF NOT EXISTS work_package TEXT,
    ADD COLUMN IF NOT EXISTS status_message TEXT,
    ADD COLUMN IF NOT EXISTS needs_human BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS last_event TEXT,
    ADD COLUMN IF NOT EXISTS last_report_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS delivery_mode TEXT;

-- PostgreSQL has no ADD CONSTRAINT IF NOT EXISTS, so each check is dropped and
-- added again in the same statement.
ALTER TABLE agent_sessions
    DROP CONSTRAINT IF EXISTS agent_sessions_handle_format,
    DROP CONSTRAINT IF EXISTS agent_sessions_phase_source_values,
    DROP CONSTRAINT IF EXISTS agent_sessions_last_event_values,
    DROP CONSTRAINT IF EXISTS agent_sessions_delivery_mode_values,
    DROP CONSTRAINT IF EXISTS agent_sessions_status_message_length,
    DROP CONSTRAINT IF EXISTS agent_sessions_task_counts,
    ADD CONSTRAINT agent_sessions_handle_format
        CHECK (handle IS NULL OR handle ~ '^[a-z][a-z0-9-]{1,31}$'),
    ADD CONSTRAINT agent_sessions_phase_source_values
        CHECK (phase_source IS NULL OR phase_source IN ('loop-state', 'artifacts', 'none')),
    ADD CONSTRAINT agent_sessions_last_event_values
        CHECK (last_event IS NULL OR last_event IN
               ('session_start', 'prompt', 'tick', 'stop', 'subagent_stop', 'end')),
    ADD CONSTRAINT agent_sessions_delivery_mode_values
        CHECK (delivery_mode IS NULL OR delivery_mode IN ('hook', 'tool')),
    ADD CONSTRAINT agent_sessions_status_message_length
        CHECK (status_message IS NULL OR char_length(status_message) <= 500),
    ADD CONSTRAINT agent_sessions_task_counts
        CHECK ((tasks_done IS NULL OR tasks_done >= 0)
               AND (tasks_total IS NULL OR tasks_total >= 0));

-- A handle is unique among live sessions. An ended session keeps its handle
-- for the record, and the handle is free for a later session.
CREATE UNIQUE INDEX IF NOT EXISTS agent_sessions_live_handle_key
    ON agent_sessions (handle)
    WHERE ended_at IS NULL AND handle IS NOT NULL;

-- The status read groups by project and change.
CREATE INDEX IF NOT EXISTS agent_sessions_board_idx
    ON agent_sessions (project, change_id)
    WHERE ended_at IS NULL;

DROP FUNCTION IF EXISTS register_agent_session(TEXT, TEXT, TEXT, TEXT[], TEXT);

CREATE OR REPLACE FUNCTION register_agent_session(
    p_agent_id TEXT,
    p_agent_type TEXT,
    p_session_id TEXT DEFAULT NULL,
    p_capabilities TEXT[] DEFAULT '{}',
    p_current_task TEXT DEFAULT NULL,
    p_delegated_from TEXT DEFAULT NULL,
    p_requested_handle TEXT DEFAULT NULL,
    p_reserved_handles TEXT[] DEFAULT '{}',
    p_project TEXT DEFAULT NULL,
    p_change_id TEXT DEFAULT NULL,
    p_phase TEXT DEFAULT NULL,
    p_phase_source TEXT DEFAULT NULL,
    p_tasks_done INTEGER DEFAULT NULL,
    p_tasks_total INTEGER DEFAULT NULL,
    p_work_package TEXT DEFAULT NULL,
    p_delivery_mode TEXT DEFAULT NULL,
    p_metadata JSONB DEFAULT NULL
) RETURNS JSONB AS $$
DECLARE
    v_session_id TEXT;
    v_handle TEXT;
    v_prefix TEXT;
    v_n INTEGER := 0;
    v_candidate TEXT;
BEGIN
    v_session_id := COALESCE(p_session_id, p_agent_id || '-' || gen_random_uuid()::TEXT);

    -- One allocation at a time; the partial unique index is the backstop.
    PERFORM pg_advisory_xact_lock(hashtext('agent_sessions_handle'));

    -- 1. A session that registers again keeps its handle unless a live
    --    session now holds it.
    SELECT s.handle INTO v_handle
    FROM agent_sessions s
    WHERE s.id = v_session_id
      AND s.handle IS NOT NULL
      AND NOT EXISTS (
          SELECT 1 FROM agent_sessions o
          WHERE o.handle = s.handle AND o.ended_at IS NULL AND o.id <> s.id
      );

    -- 2. The requested handle, when well formed, not reserved and free.
    IF v_handle IS NULL
       AND p_requested_handle ~ '^[a-z][a-z0-9-]{1,31}$'
       AND NOT (p_requested_handle = ANY(COALESCE(p_reserved_handles, '{}')))
       AND NOT EXISTS (
           SELECT 1 FROM agent_sessions o
           WHERE o.handle = p_requested_handle AND o.ended_at IS NULL AND o.id <> v_session_id
       ) THEN
        v_handle := p_requested_handle;
    END IF;

    -- 3. <prefix>-<n> with the lowest free n.
    IF v_handle IS NULL THEN
        v_prefix := CASE lower(p_agent_type)
            WHEN 'claude_code' THEN 'claude'
            WHEN 'codex' THEN 'codex'
            ELSE left(trim(both '-' from regexp_replace(lower(p_agent_type), '[^a-z0-9]', '-', 'g')), 24)
        END;
        IF v_prefix !~ '^[a-z]' THEN
            v_prefix := 'agent';
        END IF;
        LOOP
            v_n := v_n + 1;
            v_candidate := v_prefix || '-' || v_n;
            IF NOT (v_candidate = ANY(COALESCE(p_reserved_handles, '{}')))
               AND NOT EXISTS (
                   SELECT 1 FROM agent_sessions o
                   WHERE o.handle = v_candidate AND o.ended_at IS NULL AND o.id <> v_session_id
               ) THEN
                v_handle := v_candidate;
                EXIT;
            END IF;
        END LOOP;
    END IF;

    INSERT INTO agent_sessions (
        id, agent_id, agent_type, capabilities, status, last_heartbeat, current_task,
        delegated_from, handle, project, change_id, phase, phase_source,
        tasks_done, tasks_total, work_package, delivery_mode, metadata,
        last_event, last_report_at
    )
    VALUES (
        v_session_id, p_agent_id, p_agent_type, p_capabilities, 'active', NOW(), p_current_task,
        p_delegated_from, v_handle, p_project, p_change_id, p_phase, p_phase_source,
        p_tasks_done, p_tasks_total, p_work_package, p_delivery_mode,
        COALESCE(p_metadata, '{}'::JSONB),
        'session_start', NOW()
    )
    ON CONFLICT (id) DO UPDATE SET
        capabilities = EXCLUDED.capabilities,
        status = 'active',
        last_heartbeat = NOW(),
        current_task = EXCLUDED.current_task,
        delegated_from = COALESCE(EXCLUDED.delegated_from, agent_sessions.delegated_from),
        ended_at = NULL,
        handle = EXCLUDED.handle,
        project = COALESCE(EXCLUDED.project, agent_sessions.project),
        change_id = COALESCE(EXCLUDED.change_id, agent_sessions.change_id),
        phase = COALESCE(EXCLUDED.phase, agent_sessions.phase),
        phase_source = COALESCE(EXCLUDED.phase_source, agent_sessions.phase_source),
        tasks_done = COALESCE(EXCLUDED.tasks_done, agent_sessions.tasks_done),
        tasks_total = COALESCE(EXCLUDED.tasks_total, agent_sessions.tasks_total),
        work_package = COALESCE(EXCLUDED.work_package, agent_sessions.work_package),
        delivery_mode = COALESCE(EXCLUDED.delivery_mode, agent_sessions.delivery_mode),
        metadata = COALESCE(agent_sessions.metadata, '{}'::JSONB) || EXCLUDED.metadata,
        last_event = 'session_start',
        last_report_at = NOW();

    RETURN jsonb_build_object(
        'success', true,
        'session_id', v_session_id,
        'handle', v_handle
    );
END;
$$ LANGUAGE plpgsql;

COMMIT;

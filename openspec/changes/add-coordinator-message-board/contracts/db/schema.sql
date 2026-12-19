-- Plan-time database contract for add-coordinator-message-board.
--
-- This file states the shape that migrations 047 and 048 must produce. It is
-- written so that it applies to a database that already holds migrations
-- 001 to 046. The function register_agent_session is described in a comment
-- and is written in migration 047, not here.

-- ---------------------------------------------------------------------------
-- 047_agent_session_board.sql: handle and status columns on agent_sessions
-- ---------------------------------------------------------------------------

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

-- Re-runnable: PostgreSQL has no ADD CONSTRAINT IF NOT EXISTS, so each check is
-- dropped and added again in the same statement.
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

-- register_agent_session (written in migration 047):
--   The existing five-argument function is dropped and recreated with
--   p_delegated_from and the board fields (p_requested_handle, p_project,
--   p_change_id, p_phase, p_phase_source, p_tasks_done, p_tasks_total,
--   p_work_package, p_delivery_mode, p_metadata). It returns
--   {success, session_id, handle}. It takes a transaction-level advisory lock
--   before choosing a handle, clears ended_at when a session id registers
--   again, and never returns a handle equal to a reserved name.

-- ---------------------------------------------------------------------------
-- 048_agent_messages.sql: messages and deliveries
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS agent_messages (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    seq           BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
    thread_id     UUID NOT NULL,
    reply_to      UUID REFERENCES agent_messages (id),
    sender_kind   TEXT NOT NULL CHECK (sender_kind IN ('human', 'agent', 'system')),
    sender_id     TEXT NOT NULL,
    sender_handle TEXT,
    request_id    TEXT NOT NULL,
    body          TEXT NOT NULL CHECK (char_length(body) BETWEEN 1 AND 4000),
    agent_hops    INTEGER NOT NULL DEFAULT 0 CHECK (agent_hops >= 0),
    source        TEXT NOT NULL CHECK (source IN ('web', 'cli', 'mcp', 'telegram', 'email')),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT agent_messages_request_key UNIQUE (sender_kind, sender_id, request_id)
);

CREATE INDEX IF NOT EXISTS agent_messages_thread_idx
    ON agent_messages (thread_id, seq);

CREATE TABLE IF NOT EXISTS agent_message_deliveries (
    message_id       UUID NOT NULL REFERENCES agent_messages (id) ON DELETE CASCADE,
    recipient_kind   TEXT NOT NULL CHECK (recipient_kind IN ('human', 'session')),
    recipient_id     TEXT NOT NULL,
    recipient_handle TEXT,
    kind             TEXT NOT NULL CHECK (kind IN ('instruction', 'note')),
    state            TEXT NOT NULL DEFAULT 'queued'
                     CHECK (state IN ('queued', 'held', 'delivered', 'acknowledged', 'undeliverable')),
    hold_reason      TEXT CHECK (hold_reason IS NULL OR hold_reason IN ('hop_limit')),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    delivered_at     TIMESTAMPTZ,
    acknowledged_at  TIMESTAMPTZ,
    expired_at       TIMESTAMPTZ,
    PRIMARY KEY (message_id, recipient_kind, recipient_id),
    CONSTRAINT agent_message_deliveries_hold_reason_state
        CHECK (state <> 'held' OR hold_reason IS NOT NULL)
);

-- The inbox read: one recipient's queued deliveries.
CREATE INDEX IF NOT EXISTS agent_message_deliveries_inbox_idx
    ON agent_message_deliveries (recipient_kind, recipient_id, state);

-- The expiry check: queued and held deliveries by age.
CREATE INDEX IF NOT EXISTS agent_message_deliveries_pending_idx
    ON agent_message_deliveries (created_at)
    WHERE state IN ('queued', 'held');

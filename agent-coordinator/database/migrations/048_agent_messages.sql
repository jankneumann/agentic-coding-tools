-- 048: message board — agent_messages and agent_message_deliveries.
--
-- add-coordinator-message-board (design D5-D7, D10). One row per message, one
-- delivery row per recipient. The recipient's `kind` (instruction | note) is
-- stamped by the server at post time; it is never taken from the request.
--
-- Re-runnable: CREATE ... IF NOT EXISTS, DROP CONSTRAINT IF EXISTS before
-- ADD CONSTRAINT.
--
-- There are no down migrations in this repo. To undo by hand:
--   DROP TABLE IF EXISTS agent_message_deliveries;
--   DROP TABLE IF EXISTS agent_messages;

BEGIN;

CREATE TABLE IF NOT EXISTS agent_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    seq BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
    thread_id UUID NOT NULL,
    reply_to UUID REFERENCES agent_messages(id),
    sender_kind TEXT NOT NULL,
    sender_id TEXT NOT NULL,
    sender_handle TEXT,
    request_id TEXT NOT NULL,
    body TEXT NOT NULL,
    agent_hops INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE agent_messages
    DROP CONSTRAINT IF EXISTS agent_messages_sender_kind_values,
    DROP CONSTRAINT IF EXISTS agent_messages_body_length,
    DROP CONSTRAINT IF EXISTS agent_messages_hops_nonneg,
    DROP CONSTRAINT IF EXISTS agent_messages_source_values,
    DROP CONSTRAINT IF EXISTS agent_messages_request_key,
    ADD CONSTRAINT agent_messages_sender_kind_values
        CHECK (sender_kind IN ('human', 'agent', 'system')),
    ADD CONSTRAINT agent_messages_body_length
        CHECK (char_length(body) BETWEEN 1 AND 4000),
    ADD CONSTRAINT agent_messages_hops_nonneg CHECK (agent_hops >= 0),
    ADD CONSTRAINT agent_messages_source_values
        CHECK (source IN ('web', 'cli', 'mcp', 'telegram', 'email')),
    ADD CONSTRAINT agent_messages_request_key
        UNIQUE (sender_kind, sender_id, request_id);

CREATE INDEX IF NOT EXISTS agent_messages_thread_idx
    ON agent_messages (thread_id, seq);

CREATE TABLE IF NOT EXISTS agent_message_deliveries (
    message_id UUID NOT NULL REFERENCES agent_messages(id) ON DELETE CASCADE,
    recipient_kind TEXT NOT NULL,
    recipient_id TEXT NOT NULL,
    recipient_handle TEXT,
    kind TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued',
    hold_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    delivered_at TIMESTAMPTZ,
    acknowledged_at TIMESTAMPTZ,
    expired_at TIMESTAMPTZ,
    PRIMARY KEY (message_id, recipient_kind, recipient_id)
);

ALTER TABLE agent_message_deliveries
    DROP CONSTRAINT IF EXISTS agent_message_deliveries_recipient_kind_values,
    DROP CONSTRAINT IF EXISTS agent_message_deliveries_kind_values,
    DROP CONSTRAINT IF EXISTS agent_message_deliveries_state_values,
    DROP CONSTRAINT IF EXISTS agent_message_deliveries_hold_reason_values,
    DROP CONSTRAINT IF EXISTS agent_message_deliveries_hold_reason_state,
    ADD CONSTRAINT agent_message_deliveries_recipient_kind_values
        CHECK (recipient_kind IN ('human', 'session')),
    ADD CONSTRAINT agent_message_deliveries_kind_values
        CHECK (kind IN ('instruction', 'note')),
    ADD CONSTRAINT agent_message_deliveries_state_values
        CHECK (state IN ('queued', 'held', 'delivered', 'acknowledged', 'undeliverable')),
    ADD CONSTRAINT agent_message_deliveries_hold_reason_values
        CHECK (hold_reason IS NULL OR hold_reason = 'hop_limit'),
    ADD CONSTRAINT agent_message_deliveries_hold_reason_state
        CHECK (state <> 'held' OR hold_reason IS NOT NULL);

CREATE INDEX IF NOT EXISTS agent_message_deliveries_inbox_idx
    ON agent_message_deliveries (recipient_kind, recipient_id, state);

CREATE INDEX IF NOT EXISTS agent_message_deliveries_pending_idx
    ON agent_message_deliveries (created_at)
    WHERE state IN ('queued', 'held');

COMMIT;

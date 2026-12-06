-- Durable owner-scoped event inbox and review-gated action outbox.
-- Side effects remain disabled: this migration stores intents and owner decisions only.
CREATE TABLE IF NOT EXISTS domain_events (
    owner_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    event_name TEXT NOT NULL,
    aggregate_id TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    correlation_id TEXT NOT NULL,
    schema_version INTEGER NOT NULL CHECK (schema_version > 0),
    payload_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (owner_id, event_id)
);

CREATE INDEX IF NOT EXISTS idx_domain_events_owner_created
ON domain_events(owner_id, created_at DESC);

CREATE TABLE IF NOT EXISTS event_outbox (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    action_key TEXT NOT NULL,
    extension_id TEXT NOT NULL,
    extension_version TEXT NOT NULL,
    action_type TEXT NOT NULL CHECK (action_type IN ('notify_owner', 'tag_project', 'create_followup')),
    action_payload JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending_review'
        CHECK (status IN ('pending_review', 'approved', 'rejected', 'cancelled', 'processing', 'retry', 'delivered', 'dead_letter')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    locked_at TIMESTAMPTZ,
    worker_id TEXT,
    last_error_code TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_by TEXT,
    reviewed_at TIMESTAMPTZ,
    review_note TEXT NOT NULL DEFAULT '',
    delivered_at TIMESTAMPTZ,
    UNIQUE (owner_id, event_id, action_key),
    FOREIGN KEY (owner_id, event_id)
        REFERENCES domain_events(owner_id, event_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_event_outbox_owner_status_created
ON event_outbox(owner_id, status, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_event_outbox_dispatch
ON event_outbox(status, available_at, created_at)
WHERE status IN ('approved', 'retry');

ALTER TABLE domain_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE event_outbox ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE domain_events, event_outbox FROM PUBLIC, anon, authenticated;

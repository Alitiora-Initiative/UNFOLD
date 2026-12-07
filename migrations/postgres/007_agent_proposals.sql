-- AI agent contributions are immutable proposals until owner review.
CREATE TABLE IF NOT EXISTS agent_proposals (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    base_version INTEGER NOT NULL CHECK (base_version > 0),
    agent_id TEXT NOT NULL CHECK (length(agent_id) BETWEEN 1 AND 64),
    summary TEXT NOT NULL CHECK (length(summary) BETWEEN 1 AND 500),
    snapshot_json JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending_review'
        CHECK (status IN ('pending_review', 'accepted', 'rejected', 'stale')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_at TIMESTAMPTZ,
    review_note TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_agent_proposals_owner_status_created
ON agent_proposals(owner_id, status, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_agent_proposals_project_created
ON agent_proposals(owner_id, project_id, created_at DESC);

ALTER TABLE agent_proposals ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE agent_proposals FROM PUBLIC, anon, authenticated;

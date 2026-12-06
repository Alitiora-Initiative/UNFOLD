-- Durable snapshots and state for isolated Build & Verify jobs.
-- The app migration runner also creates this table before applying migrations;
-- create it here too so this script is independently applicable in Supabase.
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

-- The queue is private application data; access is enforced by the FastAPI API
-- and the worker's server-side database connection, never by a public Data API.
CREATE TABLE IF NOT EXISTS build_jobs (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    project_id TEXT NOT NULL REFERENCES code_projects(id) ON DELETE CASCADE,
    project_version INTEGER NOT NULL,
    project_name TEXT NOT NULL,
    stack TEXT NOT NULL,
    source_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('queued', 'running', 'succeeded', 'failed', 'timed_out', 'cancelled')
    ),
    queued_at TEXT NOT NULL,
    started_at TEXT,
    heartbeat_at TEXT,
    finished_at TEXT,
    worker_id TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    exit_code INTEGER,
    duration_ms INTEGER,
    logs TEXT NOT NULL DEFAULT '',
    error_code TEXT,
    cancel_requested BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS idx_build_jobs_owner_project_queued
ON build_jobs(owner_id, project_id, queued_at DESC);

CREATE INDEX IF NOT EXISTS idx_build_jobs_owner_status
ON build_jobs(owner_id, status);

CREATE INDEX IF NOT EXISTS idx_build_jobs_status_queued
ON build_jobs(status, queued_at ASC);

CREATE INDEX IF NOT EXISTS idx_build_jobs_status_heartbeat
ON build_jobs(status, heartbeat_at);


-- Supabase exposes the public schema through its Data API by default. UNFOLD
-- accesses these tables only through its trusted backend database connection.
-- RLS with no client policies prevents anon/authenticated Data API access.
ALTER TABLE applications ENABLE ROW LEVEL SECURITY;
ALTER TABLE code_projects ENABLE ROW LEVEL SECURITY;
ALTER TABLE application_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE project_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE embedding_cache ENABLE ROW LEVEL SECURITY;
ALTER TABLE usage_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE build_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE schema_migrations ENABLE ROW LEVEL SECURITY;

-- UNFOLD PostgreSQL baseline schema.
-- Safe for a new database and for a database imported from the SQLite schema.

CREATE TABLE IF NOT EXISTS applications (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    document_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
ALTER TABLE applications ADD COLUMN IF NOT EXISTS owner_id TEXT NOT NULL DEFAULT 'local';
ALTER TABLE applications ADD COLUMN IF NOT EXISTS version_number INTEGER NOT NULL DEFAULT 1;

CREATE TABLE IF NOT EXISTS code_projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    summary TEXT NOT NULL,
    stack TEXT NOT NULL,
    files_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
ALTER TABLE code_projects ADD COLUMN IF NOT EXISTS owner_id TEXT NOT NULL DEFAULT 'local';
ALTER TABLE code_projects ADD COLUMN IF NOT EXISTS version_number INTEGER NOT NULL DEFAULT 1;

CREATE INDEX IF NOT EXISTS idx_applications_owner_updated
ON applications(owner_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_code_projects_owner_created
ON code_projects(owner_id, created_at DESC);

CREATE TABLE IF NOT EXISTS application_versions (
    app_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    document_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    restored_from INTEGER,
    PRIMARY KEY (app_id, owner_id, version_number)
);
INSERT INTO application_versions
(app_id, owner_id, version_number, title, summary, document_json, created_at)
SELECT id, owner_id, version_number, title, summary, document_json, created_at
FROM applications
WHERE TRUE
ON CONFLICT (app_id, owner_id, version_number) DO NOTHING;
CREATE INDEX IF NOT EXISTS idx_application_versions_owner
ON application_versions(owner_id, app_id, version_number DESC);

CREATE TABLE IF NOT EXISTS project_versions (
    project_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    name TEXT NOT NULL,
    summary TEXT NOT NULL,
    stack TEXT NOT NULL,
    files_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    restored_from INTEGER,
    PRIMARY KEY (project_id, owner_id, version_number)
);
INSERT INTO project_versions
(project_id, owner_id, version_number, name, summary, stack, files_json, created_at)
SELECT id, owner_id, version_number, name, summary, stack, files_json, created_at
FROM code_projects
WHERE TRUE
ON CONFLICT (project_id, owner_id, version_number) DO NOTHING;
CREATE INDEX IF NOT EXISTS idx_project_versions_owner
ON project_versions(owner_id, project_id, version_number DESC);

CREATE TABLE IF NOT EXISTS embedding_cache (
    content_hash TEXT PRIMARY KEY,
    vector_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usage_events (
    request_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    action TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    reserved_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER,
    error_code TEXT,
    month_key TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    token_source TEXT NOT NULL DEFAULT 'estimated'
);
ALTER TABLE usage_events ADD COLUMN IF NOT EXISTS token_source TEXT NOT NULL DEFAULT 'estimated';
CREATE INDEX IF NOT EXISTS idx_usage_owner_month
ON usage_events(owner_id, month_key, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_usage_month_status
ON usage_events(month_key, status);

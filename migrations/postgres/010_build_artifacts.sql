-- Bounded validated archives emitted by the dedicated offline runner.
-- Payloads are kept separate from the queue/log row and fetched only through
-- the owner-scoped result-bundle query. Removing a build job removes its files.
CREATE TABLE IF NOT EXISTS build_artifacts (
    job_id TEXT PRIMARY KEY REFERENCES build_jobs(id) ON DELETE CASCADE,
    owner_id TEXT NOT NULL,
    archive BYTEA NOT NULL,
    archive_sha256 TEXT NOT NULL CHECK (archive_sha256 ~ '^[0-9a-f]{64}$'),
    file_count INTEGER NOT NULL CHECK (file_count BETWEEN 1 AND 100),
    archive_size_bytes BIGINT NOT NULL CHECK (archive_size_bytes BETWEEN 1 AND 20971520),
    expanded_size_bytes BIGINT NOT NULL CHECK (expanded_size_bytes BETWEEN 1 AND 33554432),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_build_artifacts_owner_created
    ON build_artifacts(owner_id, created_at DESC);

-- Artifacts are retrieved only through the server-side owner-scoped API.
-- Browser/client roles have no direct table access; the server role remains
-- responsible for enforcing owner_id in every lookup and mutation.
ALTER TABLE build_artifacts ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE build_artifacts FROM PUBLIC, anon, authenticated;
